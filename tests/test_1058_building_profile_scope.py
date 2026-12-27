"""A late Building Profile reply must not cross installations or view generations."""
import json
import subprocess

import pytest

from tests.test_495_building_card import FILES, _card_case
from tests.test_native_cards_responsive import FRONT, _playwright

BROWSER = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage();
    await p.setContent("<html><body></body></html>");
    for (const f of D.files) await p.addScriptTag({path:f});
    await p.evaluate(c => {
      const prefix = (id, tag) => id.replace(".", "." + tag + "_");
      const states = {}, entities = {};
      for (const tag of ["a", "b"]) {
        for (const [id, st] of Object.entries(c.states)) states[prefix(id, tag)] = st;
        for (const [id, e] of Object.entries(c.entities)) entities[prefix(id, tag)] = {...e, device_id:tag};
      }
      window.calls = [];
      const el = document.createElement("daikin-building-card");
      el.setConfig({device_id:"a", default_tab:"profile"});
      document.body.append(el);
      el.hass = {states, entities, devices:{a:{config_entry_id:"entry_a"}, b:{config_entry_id:"entry_b"}}, language:"en", user:{id:"alice",is_admin:true},
        callService: (domain, service, data) => new Promise((ok, reject) => {
          window.calls.push({domain, service, data, ok, reject});
        })};
    }, D.case);
    const card = p.locator("daikin-building-card");
    const save = card.locator('[data-act="save-profile"]');
    const status = card.locator('.pfa [role="status"]');
    const area = card.locator('[data-pf="floor_area_m2"]');
    const select = device_id => card.evaluate((el, dev) => el.setConfig({device_id:dev, default_tab:"profile"}), device_id);
    const selected = el => el._m.entryId;

    await area.fill("101");
    await save.click();
    assert.equal(await save.isDisabled(), true);
    await select("b");
    assert.equal(await card.evaluate(selected), "entry_b");
    assert.notEqual(await area.inputValue(), "101", "the other installation does not inherit the draft");
    assert.equal(await save.isDisabled(), false);
    await area.fill("202");
    await save.click();
    assert.equal(await save.isDisabled(), true);
    assert.deepEqual(await p.evaluate(() => calls.map(c => [
      c.domain, c.service, c.data.entry_id, c.data.floor_area_m2,
    ])), [["daikin_cycle_ml","set_home_profile","entry_a",101], ["daikin_cycle_ml","set_home_profile","entry_b",202]]);
    await p.evaluate(async () => { calls[0].ok(); await Promise.resolve(); });
    assert.equal(await save.isDisabled(), true, "late A success must not clear pending B");
    assert.equal(await status.count(), 0, "late A success must not appear on B");
    await p.evaluate(async () => { calls[1].ok(); await Promise.resolve(); });
    assert.match(await status.textContent(), /^Saved:/);

    // Registry rebinding can happen without a change to any entity timestamp.
    await area.fill("203");
    await save.click();
    await card.evaluate(el => {
      const h = el.hass;
      el.hass = {...h, devices:{...h.devices,b:{config_entry_id:"entry_new"}}};
    });
    assert.equal(await card.evaluate(selected), "entry_new");
    assert.equal(await save.isDisabled(), false);
    assert.equal(await status.count(), 0);
    // Revisit old entry before a rejection; only the current view owns feedback.
    await card.evaluate(el => {
      const h = el.hass;
      el.hass = {...h, devices:{...h.devices,b:{config_entry_id:"entry_b"}}};
    });
    await area.fill("204");
    await p.evaluate(async () => { calls[2].reject(Error("late")); await Promise.resolve(); });
    assert.equal(await status.count(), 0, "old A→B→A generation must not show a rejection");
    assert.equal(await area.inputValue(), "204");
    await save.click();
    assert.equal(await p.evaluate(() => calls[3].data.entry_id), "entry_b");
    await p.evaluate(async () => { calls[3].reject(Error("current")); await Promise.resolve(); });
    assert.match(await status.textContent(), /^Not saved: current/);

    await area.fill("333");
    await save.click();
    await card.evaluate(el => {el.hass={...el.hass,user:{id:"bob",is_admin:true}};});
    assert.notEqual(await area.inputValue(), "333", "new admin does not inherit old draft");
    assert.equal(await save.isDisabled(), false);
    await p.evaluate(async () => {calls[4].ok(); await Promise.resolve();});
    assert.equal(await status.count(), 0, "old admin reply not shown");
    await card.evaluate(el => {el.hass={...el.hass,user:{id:"bob",is_admin:false}};});
    assert.equal(await save.isDisabled(), true);
    await card.evaluate(el => el._saveProfile());
    assert.equal(await p.evaluate(() => calls.length), 5, "nonadmin cannot initiate service call");
    await card.evaluate(el => {el.hass={...el.hass,user:{id:"bob"}};});
    assert.equal(await save.isDisabled(), true, "unresolved admin cannot initiate service");
    await card.evaluate(el => {el.hass={...el.hass,user:{id:"bob",is_admin:true},connected:false};});
    assert.equal(await save.isDisabled(), true, "offline card is read-only");
    await card.evaluate(el => el._saveProfile());
    await card.evaluate(el => {el.hass={...el.hass,connected:true,devices:{}};});
    assert.equal(await save.isDisabled(), true, "unresolved entry cannot be used for a write");
    await card.evaluate(el => el._saveProfile());
    assert.equal(await p.evaluate(() => calls.length), 5);

  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_late_profile_save_feedback_belongs_to_original_view():
    proc = subprocess.run(
        ["node", "-e", BROWSER], text=True, capture_output=True, timeout=90, check=False,
        input=json.dumps({"files": [str(FRONT / f) for f in FILES], "case": _card_case("en")}),
    )
    assert proc.returncode == 0, proc.stderr
