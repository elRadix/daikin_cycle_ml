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
      if(channel==="beta"){await p.selectOption("#mode","act");await p.uncheck("#tariff");await p.check("#tariff");await p.check("#emhass");}
      await p.waitForTimeout(100);
      // All cards receive the synthetic state and no actual backend access.
      for(const tag of tags){const el=p.locator(`daikin-${tag}-card`);assert.ok(await el.evaluate(e=>e.shadowRoot?.textContent?.trim().length>20),tag);}
      assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[]);
      assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),"horizontal page overflow");
      console.log(`${channel} ${width}px: ${count} actual cards, language/scenario/theme and no external action`);await p.close();
    }
  } finally {if(browser)await browser.close();server.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
