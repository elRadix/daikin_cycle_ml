"""Building idle scope, verified circulation and nonnumeric electrical input (#1730)."""
from __future__ import annotations

import json
import subprocess

from tests import test_495_building_live as bl


def _cases():
    cases = {}
    for lang in bl.LANGS:
        for mode in ("idle", "passive_full", "passive_discharge", "circulation", "backup", "heating", "missing_power", "zero_power", "dhw", "cooling", "unknown", "backup_unknown", "unavailable_mode", "no_flow", "unavailable_flow"):
            case = bl._live(lang, pv=2000, emitters="underfloor+radiators+fan_coils")
            bal = next(k for k, v in case["entities"].items() if v["translation_key"] == "building_heat_balance")
            thermal = next(k for k, v in case["entities"].items() if v["translation_key"] == "thermal_power_live")
            roles = ("compressor_running", "heating_active", "defrost_active", "dhw_active", "cooling_active", "buh_active")
            active = {"idle": set(), "passive_full": set(), "passive_discharge": set(), "circulation": {"heating_active"}, "backup": {"heating_active", "buh_active"},
                      "heating": {"heating_active", "compressor_running"}, "missing_power": {"heating_active", "compressor_running"},
                      "zero_power": {"heating_active", "compressor_running"}, "no_flow": {"heating_active", "compressor_running"},
                      "unavailable_flow": {"heating_active", "compressor_running"}, "backup_unknown": {"buh_active"}, "unavailable_mode": set(),
                      "dhw": {"dhw_active", "compressor_running"}, "cooling": {"cooling_active", "compressor_running"},
                      "unknown": {"compressor_running"}}[mode]
            for role in roles:
                eid = next((k for k, v in case["entities"].items() if v["translation_key"] == role), "binary_sensor.daikin_cycle_ml_" + role)
                case["entities"][eid] = {"platform": "daikin_cycle_ml", "translation_key": role,
                                         "device_id": case["entities"][bal]["device_id"]}
                case["states"][eid] = {"state": "unavailable" if mode == "unavailable_mode" and role in ("heating_active", "buh_active") else "on" if role in active else "off", "attributes": {}}
            case["states"][bal]["attributes"].update(mode={"idle": "off", "passive_full": "full", "passive_discharge": "discharging",
                                                              "unknown": "unknown", "backup_unknown": "unknown"}.get(mode, "charging"),
                                                        heat_pump_kw=None if mode in ("unknown", "backup_unknown", "unavailable_mode") else 5)
            case["states"][thermal].update(state="unavailable" if mode == "unavailable_flow" else "5")
            case["states"][thermal]["attributes"].update(lwt_c=45, return_c=40, input_flow_lmin=0 if mode == "no_flow" else 15, input_dt_k=5,
                                                           input_power_w=None if mode == "missing_power" else 0 if mode == "zero_power" else 1200)
            cases[lang + ":" + mode] = case
    return cases


def test_space_circulation_and_idle_do_not_reuse_stale_water_values():
    cases = _cases()
    runner = bl.RUNNER.replace(", ua: m.ua", ", scope: {heat:L.heat,el:L.el,flow:L.flow,lwt:L.lwt,ret:L.ret,flowing:L.flowing,balance:m.battery.balance}, ua: m.ua")
    result = subprocess.run(["node", "-e", runner], capture_output=True, text=True, timeout=30, check=False,
                            input=json.dumps({"files": [str(bl.FRONT / f) for f in reversed(bl.FILES)],
                                              "cases": cases, "keys": ["hp", "sup", "ret", "rad", "fc", "pv"]}))
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    for key, case in out["cases"].items():
        lang, mode = key.split(":")
        live, pop, t = case["scope"], case["pops"], out["T"][lang]
        if mode in ("idle", "passive_full", "passive_discharge", "dhw", "cooling", "unknown", "backup_unknown", "unavailable_mode"):
            assert live["flow"] is live["lwt"] is live["ret"] is None, key
            assert not live["flowing"]
            assert all(pop[k] == t["p_unknown_scope" if mode in ("unknown", "backup_unknown", "unavailable_mode") else "p_non_space"] for k in ("sup", "ret", "rad", "fc")), key
            assert live["heat"] == (None if mode in ("unknown", "backup_unknown", "unavailable_mode") else 0)
        elif mode in ("no_flow", "unavailable_flow"):
            assert not live["flowing"] and pop["sup"] == t["p_water_unknown"] and pop["ret"] == t["p_water_unknown"], key
        else:
            assert live["flow"] == 15 and live["lwt"] == 45 and live["ret"] == 40 and live["flowing"], key
        if mode == "missing_power":
            assert pop["pv"] == t["p_pv_input_none"].replace("{pv}", "2,00" if lang != "en" else "2.00"), key
            assert "—" not in pop["pv"]
        if mode == "zero_power":
            assert live["el"] == 0 and "—" not in pop["pv"] and pop["pv"].startswith(t["p_pv_input_zero"].split("{pv}")[0]), key
        if mode == "backup":
            assert t["p_buh"].strip() in pop["hp"] and live["el"] == 1.2, key


def test_mounted_idle_and_circulation_scope():
    import pytest

    from tests.test_native_cards_responsive import _playwright

    if not _playwright():
        pytest.skip("Playwright unavailable")
    cases = {k: v for k, v in _cases().items() if k in ("nl:idle", "nl:circulation", "nl:backup", "nl:missing_power")}
    js = r"""
const {chromium}=require('playwright'), fs=require('fs'), assert=require('node:assert/strict');
const D=JSON.parse(fs.readFileSync(0,'utf8'));
(async()=>{const browser=await chromium.launch();try{const p=await browser.newPage({viewport:{width:430,height:1000}});
  const errors=[];p.on('pageerror', e=>errors.push(e.message));
  await p.setContent('<style>body{margin:0;font:14px Arial,sans-serif;--primary-text-color:#222;--secondary-text-color:#555;--card-background-color:#fff;--divider-color:#ddd}ha-card{display:block}</style>');
  for(const f of D.files)await p.addScriptTag({content:fs.readFileSync(f,'utf8')});
  for(const width of [430,1040]){await p.setViewportSize({width,height:1000});
    for(const [name,c] of Object.entries(D.cases)){
      await p.evaluate(c=>{document.body.replaceChildren();const el=document.createElement('daikin-building-card');el.setConfig(c.config);document.body.appendChild(el);el.hass={...c,language:'nl',locale:{language:'nl'},connected:true,user:{is_admin:false,id:'fixture'},callWS:async()=>({}),callService(){throw Error('fixture write')}};},c);
      const card=p.locator('daikin-building-card');await card.locator('[data-pop="sup"]').first().click();
      const text=await card.locator('.lvpop').innerText();
      const live=await card.evaluate(e=>({flow:e._m.live.flow,flowing:e._m.live.flowing,run:e._m.live.run,buh:e._m.live.buh,el:e._m.live.el}));
      const mode=name.split(':')[1];
      if(mode==='idle'){assert.equal(live.flow,null);assert.equal(live.flowing,false);assert.doesNotMatch(text,/45,0|15,0/);}
      else{assert.equal(live.flow,15);assert.equal(live.flowing,true);assert.match(text,/45,0/);}
      if(mode==='backup') {assert.equal(live.run,false);assert.equal(live.buh,true);assert.equal(live.el,1.2);}
      if(mode==='missing_power'){await card.locator('div[data-pop="pv"]').first().click();assert.match(await card.locator('.lvpop').innerText(),/nu onbekend/);}
      assert.deepEqual(errors,[]);assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
      if(process.env.DCM_BUILDING_SCOPE_SHOTS_DIR){await p.waitForTimeout(1000);await card.screenshot({path:process.env.DCM_BUILDING_SCOPE_SHOTS_DIR+'/'+mode+'-'+width+'.png'});}
    }
  }
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exit(1)});
"""
    result = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=90, check=False,
                            input=json.dumps({"files": [str(bl.FRONT / f) for f in reversed(bl.FILES)], "cases": cases}))
    assert result.returncode == 0, result.stderr
