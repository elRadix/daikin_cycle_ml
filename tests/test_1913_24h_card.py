"""Actual Chromium 24-hour timestamps on Planner history and defrost learning."""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone

import pytest

from tests import test_652_planner_card as card
from tests.test_1474_browser import CONTROL, PRELUDE
from tests.test_1828_simple_planner import _case
from tests.test_efficiency_native_card import _playwright


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_24_hour_history_and_shared_defrost(tmp_path):
    fixture = _case()
    fixture["config"] = {"time_zone": "Europe/Brussels", "currency": "EUR"}
    times = [
        int(datetime(2026, 10, 25, 0, 35, tzinfo=timezone.utc).timestamp()),
        int(datetime(2026, 10, 25, 1, 35, tzinfo=timezone.utc).timestamp()),
        int(datetime(2026, 10, 25, 17, 35, tzinfo=timezone.utc).timestamp()),
        int(datetime(2026, 10, 25, 23, 0, tzinfo=timezone.utc).timestamp()),
    ]
    control = fixture["states"][CONTROL]["attributes"]
    control["notification_log"] = [{**control["notification_log"][0], "ts": t} for t in times]
    control["advice_log"] = [{"ts": t, "action": "Preheat", "blueprint": "cheap_hours_preheat"} for t in times]
    js = PRELUDE + r"""
    await p.setViewportSize({width:320,height:900});
    const result=await p.evaluate(({D})=>D.langs.map(lang=>{
      document.body.replaceChildren();
      const el=document.body.appendChild(document.createElement("daikin-planner-card"));
      el.setConfig({default_tab:"advice",language:lang});
      el.hass={...structuredClone(D.fixture),language:lang,connected:true,user:{id:"a",is_admin:false},callWS:async()=>({})};
      const root=el.shadowRoot, notices=[...root.querySelectorAll("time")].map(e=>({ts:Date.parse(e.dateTime)/1000,text:e.textContent})),
        advice=[...root.querySelectorAll("[data-log-actor]")].map(e=>e.textContent);
      const defrost=document.createElement("div");
      const samples=D.times.map(t=>{
        defrost.innerHTML=window.DcmDefrostLearning.render({status:"learning",as_of:t},lang,t,"Europe/Brussels");
        return defrost.querySelector("p").textContent;
      });
      return {lang,notices,advice,samples};
    }),{D});
    process.stdout.write(JSON.stringify(result));
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exit(1)});
"""
    data = {"fixture": fixture, "files": [str(card.FRONT / n) for n in [*card.FILES, "dcm-defrost-learning.js"]],
            "langs": card.LANGS, "times": times, "out": str(tmp_path)}
    result = subprocess.run(["node", "-e", js], text=True, capture_output=True, timeout=70,
                            check=False, input=json.dumps(data, default=str))
    assert result.returncode == 0, result.stderr
    for row in json.loads(result.stdout):
        lang = row["lang"]
        assert {r["ts"] for r in row["notices"]} == set(times), row
        assert len(row["advice"]) == 4, row
        for ts, expect, defrost in zip(times, ("02:35", "02:35", "18:35", "00:00"), row["samples"], strict=True):
            actual = next(r["text"] for r in row["notices"] if r["ts"] == ts)
            assert expect in actual and expect in defrost and any(expect in a for a in row["advice"]), (lang, expect, row)
