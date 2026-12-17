"""Daily Summary tabs retain readable labels and keyboard destinations on narrow cards."""
from __future__ import annotations

import json
import subprocess

import pytest

from tests.test_daily_summary_native_card import CARD, _fixture, _playwright


BROWSER = r"""
const assert = require("node:assert/strict"), fs = require("node:fs");
const { chromium } = require("playwright");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    for (const [width, size, lang, theme, hasTouch] of [
      [320,16,"en","light",false], [360,16,"nl","dark",true], [320,16,"fr","light",false],
      [320,20,"nl","light",false], [320,20,"fr","dark",true], [390,20,"it","dark",false],
    ]) {
      const p = await b.newPage({viewport:{width,height:900},colorScheme:theme,hasTouch});
      await p.setContent("<style>body{margin:0;padding:16px;font:" + size + "px Arial,sans-serif}</style><main></main>");
      await p.addScriptTag({content:fs.readFileSync(D.card,"utf8")});
      await p.evaluate(c => {
        const card = document.createElement("daikin-daily-summary-card");
        card.setConfig({default_tab:"overview"});
        document.querySelector("main").append(card);
        card.hass = {states:c.states,entities:c.entities,language:c.lang};
      }, D.cases[lang]);

      const card = p.locator("daikin-daily-summary-card");
      const tabs = card.getByRole("tab");
      const panel = card.getByRole("tabpanel");
      assert.equal(await tabs.count(), 6);
      const sizes = await tabs.evaluateAll(els => els.map(el => [el.textContent,el.clientWidth,el.scrollWidth]));
      for (const [label, client, scroll] of sizes) {
        assert.ok(scroll <= client + 1, JSON.stringify({width,size,lang,label,client,scroll}));
      }
      assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      const selected = () => tabs.and(card.locator('[aria-selected="true"]'));
      async function expectTab(name, focused = true) {
        assert.equal(await selected().getAttribute("data-tab"), name);
        assert.equal(await card.locator('[role="tab"][tabindex="0"]').count(), 1);
        assert.equal(await selected().getAttribute("tabindex"), "0");
        assert.equal(await panel.getAttribute("aria-labelledby"), await selected().getAttribute("id"));
        assert.equal(await selected().getAttribute("aria-controls"), await panel.getAttribute("id"));
        if (focused) assert.ok(await selected().evaluate(el => el.getRootNode().activeElement === el));
      }
      const expectedLabels = sizes.map(([label]) => label);
      for (const label of expectedLabels) assert.equal(await card.getByRole("tab",{name:label,exact:true}).count(),1);
      await selected().focus();
      await p.keyboard.press("ArrowRight"); await expectTab("quality");
      await p.keyboard.press("End"); await expectTab("events");
      await p.keyboard.press("ArrowRight"); await expectTab("today");
      await p.keyboard.press("ArrowLeft"); await expectTab("events");
      await p.keyboard.press("Home"); await expectTab("today");
      await p.keyboard.press("Tab");
      assert.ok(await panel.evaluate(el => el.getRootNode().activeElement === el));
      if (hasTouch) await tabs.nth(4).tap(); else await tabs.nth(4).click();
      await expectTab("duration", false);

      await card.evaluate(el => el.setConfig({tabs:["events","overview","today"],default_tab:"overview"}));
      assert.equal(await tabs.count(), 3);
      await selected().focus();
      await p.keyboard.press("Home"); await expectTab("events");
      await p.keyboard.press("ArrowLeft"); await expectTab("today");
      await p.keyboard.press("ArrowRight"); await expectTab("events");
      await p.close();
    }
  } finally { await b.close(); }
})().catch(err=>{ console.error(err); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="Playwright (node) not installed")
def test_daily_summary_tab_labels_and_navigation_on_narrow_cards() -> None:
    proc = subprocess.run(
        ["node", "-e", BROWSER], capture_output=True, text=True, timeout=90, check=False,
        input=json.dumps({"card": str(CARD), "cases": {lang: _fixture(lang) for lang in ("en", "nl", "fr", "it")}}),
    )
    assert proc.returncode == 0, proc.stderr
