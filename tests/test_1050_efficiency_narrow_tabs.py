"""The native Efficiency tab strip keeps readable labels and full accessible names."""
import json
import subprocess

import pytest

from tests.test_efficiency_native_card import FRONT, ORDER, _case, _playwright

BROWSER = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    const labels = {
      en:["Live","Today","Efficiency","Curve","Advice","Control"],
      nl:["Live","Vandaag","Rendement","Stooklijn","Advies","Regeling"],
      fr:["Direct","Aujourd'hui","Rendement","Loi d'eau","Conseil","Pilotage"],
      it:["Live","Oggi","Efficienza","Curva","Consigli","Controllo"],
    };
    for (const dark of [false,true]) {
      const p = await b.newPage({viewport:{width:320,height:800},colorScheme:dark?"dark":"light",hasTouch:true});
      p.setDefaultTimeout(5000);
      await p.setContent("<style>body{margin:0;font:14px Arial,sans-serif}</style>");
      for (const f of D.files) await p.addScriptTag({path:f});
      await p.evaluate(({c,dark}) => {
        Date.now = () => Date.parse(c.now);
        document.documentElement.style.cssText = dark
          ? "--card-background-color:#20252a;--primary-text-color:#f1f3f5;--secondary-text-color:#bbc9d7;--divider-color:#3e4853;--secondary-background-color:#2b3038"
          : "--card-background-color:#fff;--primary-text-color:#18232c;--secondary-text-color:#4e5e6b;--divider-color:#dbe4eb;--secondary-background-color:#f2f6f9";
        const el = document.createElement("daikin-efficiency-card");
        el.setConfig({default_tab:"today",range:"24h"});
        document.body.append(el);
        window.fixture = {states:c.states,entities:c.entities,callWS:async()=>c.history,
          callService:()=>{throw Error("Read-only tab interaction called a service");}};
      }, {c:D.case,dark});
      const card = p.locator("daikin-efficiency-card"), bar = card.getByRole("tablist");
      for (const width of [320,360,390,900]) {
        await p.setViewportSize({width,height:800});
        for (const lang of ["fr","en","nl","it"]) {
          await p.evaluate(lang => { document.querySelector("daikin-efficiency-card").hass={...window.fixture,language:lang}; },lang);
          const tabs = bar.getByRole("tab");
          assert.equal(await tabs.count(),6);
          for (const [i,name] of labels[lang].entries()) {
            const button=tabs.nth(i), visual=button.locator(".tn");
            const m=await visual.evaluate(e=>[e.scrollWidth,e.clientWidth,e.innerText]);
            assert(m[0]<=m[1]+1, JSON.stringify({width,lang,dark,name,measure:m}));
            assert(m[2].length>=3, JSON.stringify({width,lang,name,visual:m[2]}));
            assert.match(await button.ariaSnapshot(), new RegExp(name.replace(/[.*+?^${}()|[\]\\]/g,"\\$&")));
          }
          assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
          if (width===320 && lang==="fr") {
            const today = bar.getByRole("tab",{name:/^Ce jour · Aujourd'hui/});
            assert.equal(await today.locator(".tn").innerText(),"Ce jour");
            await today.tap();
            assert.equal(await today.getAttribute("aria-selected"),"true");
            assert.equal(await card.getByRole("tabpanel").getAttribute("aria-labelledby"),"eff-tab-today");
            await today.press("End");
            assert.equal(await tabs.last().getAttribute("aria-selected"),"true");
            assert.equal(await tabs.last().evaluate(e=>e.getRootNode().activeElement===e),true);
            await tabs.last().press("ArrowRight");
            assert.equal(await tabs.first().getAttribute("aria-selected"),"true");
          }
          if (width===900 && lang==="fr") assert.equal(await tabs.nth(1).locator(".tn").innerText(),"Aujourd'hui");
        }
      }
      await p.close();
    }
  } finally { await b.close(); }
})().catch(err=>{console.error(err);process.exitCode=1;});
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_labels_fit_and_keep_full_names_across_mobile_themes():
    proc = subprocess.run(
        ["node", "-e", BROWSER], text=True, capture_output=True, timeout=90, check=False,
        input=json.dumps({"files": [str(FRONT / f) for f in ORDER], "case": _case()}),
    )
    assert proc.returncode == 0, proc.stderr
