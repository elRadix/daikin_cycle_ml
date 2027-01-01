/* Browser smoke for an already assembled Pages artifact. No network except optional HA embed. */
const assert = require("node:assert/strict");
const fs = require("node:fs"), path = require("node:path"), http = require("node:http");
const { chromium } = require("playwright");
const root = path.resolve(process.argv[2] || "_site"), official = process.argv.includes("--official");
(async () => {
  const server = http.createServer((req, res) => {
    let p = path.resolve(root, "." + new URL(req.url, "http://localhost").pathname);
    if (!p.startsWith(root + path.sep) || !fs.existsSync(p)) {res.writeHead(404);res.end();return;}
    if(fs.statSync(p).isDirectory()) p=path.join(p,"index.html");
    const mime={".js":"text/javascript",".html":"text/html",".css":"text/css",".json":"application/json"};
    res.setHeader("content-type",mime[path.extname(p)]||"application/octet-stream");res.end(fs.readFileSync(p));
  });
  await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
  const origin=`http://127.0.0.1:${server.address().port}`;
  let browser;
  try {
    browser=await chromium.launch(process.env.DCM_TEST_CHROMIUM ? {executablePath:process.env.DCM_TEST_CHROMIUM,args:["--no-sandbox"]} : {});
    for (const [channel,width] of [["stable",390],["beta",390],["beta",1024]]) {
      const p=await browser.newPage({viewport:{width,height:900}}), errors=[], unexpected=[];
      p.on("pageerror",e=>errors.push(e.message));
      await p.route("**/*",route=>{const url=route.request().url();if(url.startsWith(origin)||url.startsWith("data:")||url.startsWith("blob:"))return route.continue();if(url.startsWith("https://demo.home-assistant.io/"))return official?route.continue():route.abort();unexpected.push(url);return route.abort();});
      await p.goto(`${origin}/demo/${channel}/`);
      await p.waitForFunction(mode=>document.querySelector("#status").textContent.startsWith(mode),official?"Home Assistant demo frontend":"Standalone preview",{timeout:25000});
      const count=channel==="stable"?5:6;
      // Pierce HA shadow roots in the embedded case; actual DCM card markup is required.
      assert.equal(await p.locator("dcm-safe-demo").count(),count);
      const tags=["daily-summary","efficiency","performance","building","reports",...(channel==="beta"?["planner"]:[])];
      for(const tag of tags)assert.equal(await p.locator(`daikin-${tag}-card`).count(),1);
      for(const lang of ["nl","fr","it","de","pl","en"]) await p.selectOption("#language",lang);
      await p.selectOption("#scenario","dhw");await p.selectOption("#theme","dark");
      if(channel==="beta"){
        assert.equal(await p.locator("dcm-safe-demo").first().locator("daikin-planner-card").count(),1,"Planner is first");
        const planner=p.locator("daikin-planner-card");
        await p.selectOption("#mode","ask");await p.selectOption("#mode","act");await p.uncheck("#tariff");await p.check("#tariff");await p.check("#emhass");
        await planner.locator('[data-tab="water"]').first().click();
        const week=planner.locator(".hw-plan7");await week.waitFor();
        await week.locator('[data-hw-week="open"][data-day="1"]').click();
        if(width===390&&process.env.DCM_DEMO_SHOTS){fs.mkdirSync(process.env.DCM_DEMO_SHOTS,{recursive:true});await planner.screenshot({path:path.join(process.env.DCM_DEMO_SHOTS,"hot-water-week-mobile.png"),animations:"disabled"});}
        await week.locator('[data-hw-week="add"]').click();await week.locator('[data-hw-week="send"]').waitFor();await week.locator('[data-hw-week="cancel"]').click();
        await week.locator('[data-hw-week="move"]').first().click();await week.locator('[data-hw-week="later"]').click();await week.locator('[data-hw-week="send"]').waitFor();await week.locator('[data-hw-week="cancel"]').click();
        await week.locator('[data-hw-week="remove"]').first().click();await week.locator('[data-hw-week="send"]').click();
        await p.waitForFunction(()=>document.getElementById("demo-action-status").textContent.includes("schedule preview was not saved"),null,{timeout:5000});
        assert.equal(await week.locator('[data-hw-week="remove"]').count(),2,"refusal leaves both original runs");
        await p.selectOption("#week-scenario","conflict");await week.getByText(/Smart hot water has moved a run/).first().waitFor();
        assert.equal(await week.locator('[data-hw-week="send"]').count(),0);
        await p.selectOption("#week-scenario","off");await week.locator(".note").filter({hasText:/schedule in Onecta is off/}).first().waitFor({timeout:8000});
        await p.selectOption("#week-scenario","normal");
        await planner.locator(".dp-boost > summary").click();
        await planner.locator('[data-hw-boost="preview"]').click();
        await planner.locator(".hw-extra").getByRole("status").getByText(/Preview only/).waitFor();
        await planner.locator('[data-dp-page="details"]').click();
        const learned=planner.locator('[data-dp-fold="learned"]');await learned.locator(":scope > summary").click();await planner.locator(".hw-learning").waitFor();
        await p.selectOption("#learning-scenario","sparse");await planner.locator(".hw-learning progress").waitFor();
        await p.selectOption("#learning-scenario","ready");await planner.locator(".hw-learning").waitFor();
        await planner.locator(".dp-back").click();
        await planner.locator('[data-tab="savings"]').first().click();
        await planner.locator('[data-sp="week"]').click();
        await planner.getByText(/Preliminary/).first().waitFor();
        await planner.locator('[data-tab="control"]').first().click();
        if(width===390&&process.env.DCM_DEMO_SHOTS){const room=planner.locator('[data-pc-feature="room_temp_climate_start_stop"]');await room.waitFor();assert.match(await room.innerText(),/Automatic/);await room.screenshot({path:path.join(process.env.DCM_DEMO_SHOTS,"room-automatic-mobile.png"),animations:"disabled"});await planner.screenshot({path:path.join(process.env.DCM_DEMO_SHOTS,"control-full-mobile.png"),animations:"disabled"});}
        await planner.locator("[data-planner-settings]").first().click();
        const comfort=planner.locator('[data-dp-fold="s-comfort"]');await comfort.waitFor();if(await comfort.getAttribute("open")===null)await comfort.locator(":scope > summary").click();
        await planner.locator('[data-sf="plan_preheat_k"]').first().waitFor();
        assert.equal(await planner.locator('[data-sf="plan_preheat_k"]').first().inputValue(),"1");
        await planner.locator('[data-sf="plan_preheat_k"]').first().press("ArrowRight");
        await planner.locator('[data-st="save"]').click();
        await p.waitForFunction(()=>document.getElementById("demo-action-status").textContent.includes("Simulation only"),null,{timeout:5000});
      }
      await p.waitForTimeout(100);
      // All cards receive the synthetic state and no actual backend access.
      for(const tag of tags){const el=p.locator(`daikin-${tag}-card`);assert.ok(await el.evaluate(e=>e.shadowRoot?.textContent?.trim().length>20),tag);}
      assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[]);
      assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),"horizontal page overflow");
      console.log(`${channel} ${width}px: ${count} actual cards, language/scenario/theme and no external action`);await p.close();
    }
  } finally {if(browser)await browser.close();server.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
