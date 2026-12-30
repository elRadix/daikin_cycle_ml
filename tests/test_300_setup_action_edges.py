"""Shared native Setup action guards on disconnected and invalid input paths."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

FRONT = Path(__file__).resolve().parents[1] / "custom_components/daikin_cycle_ml/frontend"
NODE = r"""
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const dir=JSON.parse(fs.readFileSync(0,"utf8"));
global.window={};
let nodes=[],input={value:"",dataset:{sf:"comfort_max_c"},validity:{badInput:true},getAttribute:k=>k==="data-sf"?"comfort_max_c":null};
global.document={createElement:()=>{const n={replaceChildren(){},querySelectorAll:()=>[input],addEventListener:(k,fn)=>n[k]=fn};nodes.push(n);return n}};
require(path.join(dir,"dcm-setup.js"));const S=window.DcmSetup;
window.dcmPatchSetup=()=>{};
const response={response:{entry_id:"entry",version:"2",checks:[],rules:{},fields:[{kind:"number",key:"comfort_max_c",label:"Max",min:10,max:30,step:.5,set:true,value:20,default:21}]}};
const requests=[],hass={user:{id:"a",is_admin:true},connected:true,states:{},callWS:req=>new Promise(resolve=>requests.push({req,resolve}))};
const el={_hass:hass},shadow={insertBefore(){},firstChild:null},host={getRootNode:()=>shadow,insertBefore(){},appendChild(){}},root={};
const setup=S.mount(el,{card:"building",version:"1",host,root,entry:()=>"entry",info:()=>({lang:"en",ids:{}})});
const panel=nodes[1],save=()=>panel.click({target:{getAttribute:k=>k==="data-ds"?"save":null}});
const tick=async()=>{await Promise.resolve();await Promise.resolve();};
const count=service=>requests.filter(x=>x.req.service===service).length;
const failures={};const expect=(k,got,want)=>{try{assert.deepEqual(got,want)}catch{failures[k]={got,want}}};
(async()=>{
 setup.open();requests[0].resolve(response);await tick();
 save();await tick();expect("invalid numeric input cannot clear",count("set_card_settings"),0);
 // Resolve a wrongly accepted request on the baseline, so later checks remain independent.
 for(const r of requests.filter(x=>x.req.service==="set_card_settings")) r.resolve({response:{}});
 await tick();
 const read=setup.load();const late=requests.at(-1),before=count("get_card_setup");
 el._hass={...hass,connected:false};setup.refreshPermissions();expect("offline prevents fresh setup read",count("get_card_setup"),before);
 late.resolve(response);await read;expect("retire stale response",setup.state.data,null);
 input.validity.badInput=false;input.value="24";const writes=count("set_card_settings");save();await tick();expect("offline prevents setting write",count("set_card_settings"),writes);
 for(const r of requests.filter(x=>x.req.service==="set_card_settings"))r.resolve({response:{}});
 await tick();
 el._hass=hass;setup.refreshPermissions();const recent=requests.at(-1);
 expect("reconnect reloads",count("get_card_setup"),before+1);
 if(recent.req.service==="get_card_setup")recent.resolve(response);await tick();
 // Remove delayed refresh timers from the synthetic process.
 const originalTimer=global.setTimeout;global.setTimeout=()=>0;
 const pre=count("set_card_settings");input.value="";save();await tick();expect("explicit clear writes",count("set_card_settings"),pre+1);
 expect("clear payload",requests.at(-1).req.service_data.settings?.comfort_max_c,null);
 if(requests.at(-1).req.service==="set_card_settings") requests.at(-1).resolve({response:{}});
 await tick();global.setTimeout=originalTimer;
 if(Object.keys(failures).length){console.error(JSON.stringify(failures));process.exitCode=1;}
})().catch(err=>{console.error(err);process.exitCode=1});
"""


def test_setup_actions_retire_invalid_and_offline_requests() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required")
    result = subprocess.run(
        [node, "-e", NODE], input=json.dumps(str(FRONT)), text=True, capture_output=True, timeout=60, check=False
    )
    assert result.returncode == 0, result.stderr
