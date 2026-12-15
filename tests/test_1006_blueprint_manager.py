"""Read-only inventory at the Home Assistant frontend API boundary."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[1] / "custom_components/daikin_cycle_ml/frontend/dcm-blueprint-manager.js"
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="Node required")
def test_blueprint_manager_admin_inventory_and_safety_review() -> None:
    script = r"""
const assert = require('node:assert/strict');
require(process.argv[1]);
const M = globalThis.DCMBlueprintManager;
const url = (domain, id) => 'https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/beta/blueprints/'
    + domain + '/daikin_cycle_ml/' + id + '.yaml';
const a = 'room_temp_climate_start_stop', s = 'p1p2_curve_sync';
const cat = {
  [a]: { version: '1.10.2', domain: 'automation', url: url('automation', a) },
  [s]: { version: '1.3.2', domain: 'script', url: url('script', s) },
};
const path = 'daikin_cycle_ml/' + a + '.yaml';
const file = (version, source = url('automation', a)) =>
  ({metadata: {description: 'Version ' + version + '. Details', name: 'Room Start/Stop', source_url: source}});
const intents = [];
const admin = { user: {is_admin: true}, async callWS(message) {
  intents.push(message);
  if (message.domain === 'script') throw new Error('unreachable');
  return {[path]: file('1.9.9')};
}};
(async () => {
  for (const hass of [undefined, {...admin, user: {}}, {...admin, user: {is_admin: false}}]) {
    const inv = await M.load(hass, cat);
    assert.equal(inv.status, 'admin_required');
    assert.equal(M.review(inv, cat).rows[0].reason, 'admin_required');
  }
  assert.equal(intents.length, 0);
  const loaded = await M.load(admin, cat);
  assert.equal(loaded.status, 'partial');
  assert.deepEqual(intents, ['automation', 'script'].map(domain => ({type:'blueprint/list', domain})));
  const instances = {'automation.off':{blueprint:a, enabled:false}, 'script.other':{blueprint:a, enabled:true}};
  const plan = M.review(loaded, cat, instances);
  assert.equal(plan.rows[1].reason, 'inventory_unavailable');
  assert.deepEqual(plan.rows[0], {
    id:a, domain:'automation', name:'Room Start/Stop', localVersion:'1.9.9', availableVersion:'1.10.2',
    path, status:'update_available', reason:'unverified_content',
    consumers:[{id:'automation.off', enabled:false}], canUpdate:false,
  });
  assert.equal(plan.updates, 1);
  assert.equal(plan.canUpdate, false);
  assert.equal(plan.reason, 'review_only');
  assert.equal(M.review(loaded, cat).rows[0].reason, 'consumer_binding_unknown');
  instances['automation.off'].enabled = true;
  assert.equal(M.review(loaded, cat, instances).rows[0].reason, 'active_consumer');
  assert.equal(M.review(loaded, cat, instances, {held:[{automation:'automation.off'}]}).rows[0].reason, 'active_hold');
  assert.equal(M.review(loaded, cat, {}, {held:[{blueprint:a}]}).rows[0].reason, 'active_hold');
  const review = files => M.review({status:'ready', domains:{automation:{status:'ready',files}}}, cat, {}).rows[0];
  assert.equal(review({}).status, 'missing');
  assert.equal(review({[path]:file('1.10.2')}).status, 'current');
  assert.equal(review({[path]:file('1.11.0')}).status, 'newer');
  assert.equal(review({[path]:file('1.9.9-beta.1')}).reason, 'unknown_version');
  assert.equal(review({[path]:file('1.9.9.1')}).reason, 'unknown_version');
  assert.equal(review({[path]:{metadata:{...file('1.9.9').metadata, description:'Version 1.2.3; version 1.9.9'}}}).reason, 'unknown_version');
  assert.equal(review({[path]:file('1.9.9',url('script',a))}).reason, 'unverified_source');
  assert.equal(review({[path]:file('1.9.9','https://example.com/fake.yaml')}).reason, 'unverified_source');
  assert.equal(review({['custom/' + a + '.yaml']:file('1.9.9')}).reason, 'unverified_source');
  assert.equal(review({[path]:file('1.9.9'),['custom/' + a + '.yaml']:file('1.8.0')}).reason, 'ambiguous_file');
  assert.equal(review({[path]:{error:'invalid YAML'}}).reason, 'unverified_source');
  const invalid = {...cat, [a]:{...cat[a],url:'https://example.com/foo'}};
  assert.equal(M.review(loaded, invalid, instances).rows[0].reason, 'invalid_catalog');
  const offline = await M.load({user:{is_admin:true}, callWS: async () => null}, cat);
  assert.equal(offline.status,'unavailable');
  const emptyFiles = await M.load({user:{is_admin:true}, callWS: async () => ({})}, cat);
  assert.equal(emptyFiles.status,'ready');
  assert(M.review(emptyFiles,cat,{}).rows.every(row => row.status === 'missing' && !row.canUpdate));
  assert.equal(intents.length, 2);
})().catch(err => { console.error(err); process.exitCode = 1; });
"""
    assert NODE is not None
    subprocess.run([NODE, "-e", script, str(MODULE)], check=True, capture_output=True, text=True)
