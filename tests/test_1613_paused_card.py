"""#1613: the Control tab says until when a function is paused, in a real browser."""
from __future__ import annotations

import json
import subprocess
import time

import pytest

from tests import test_652_planner_card as card
from tests.test_1606_room_pause import CONTROL, LINE, ROOM, SENSOR, _playwright, blocked_case


PRESS = r"""
    // The button sends one request. A refusal says so; an accepted one takes the line away at once.
    D.fixture.states[D.control].attributes.native_control.paused_functions=D.kinds.paused;
    out.press=await p.evaluate(async({D})=>{
      document.body.replaceChildren();
      const el=document.body.appendChild(document.createElement("daikin-planner-card")), sent=[], seen=[];
      let refuse=true;
      el.setConfig({default_tab:"control",language:"nl"});
      el.hass={...D.fixture,language:"nl",connected:true,user:{id:"a",is_admin:true},callWS:async m=>{
        if(m.action!=="resume_function") return {};
        sent.push(m.feature); if(refuse) throw new Error("x"); return {};}};
      const at=s=>el.shadowRoot.querySelector("[data-pc-"+s+"]"), wait=()=>new Promise(r=>setTimeout(r,60));
      at("resume").click(); seen.push(at("resume").disabled); await wait(); seen.push(at("paused").innerText);
      refuse=false; at("resume").click(); at("resume").click(); await wait(); seen.push(at("paused")===null);
      return [sent.length,...seen];
    },{D});
    process.stdout.write(JSON.stringify(out));"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_control_tab_says_until_when():
    fixture = blocked_case("missing_or_ambiguous_feedback")
    now = int(time.time())
    fixture["states"][SENSOR]["last_updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    fixture["states"][CONTROL]["attributes"].update(blueprints={}, blueprint_catalog={}, native_control=dict(
        mode="off", phase="shadow", planner_api=1, requested_modes={ROOM: "act"}, function_modes={ROOM: "act"},
        functions={ROOM: "paused_by_you"}, function_backends={ROOM: "onecta"}, native_advice={"decisions": {ROOM: "no_opportunity"}}))
    script = (LINE.replace('["wait","learned"].map(k=>row.querySelector("[data-pc-room-"+k+"]")?.innerText||"")',
                           '[row.querySelector("[data-pc-paused]")?.innerText||"", row.innerText]')
              .replace("process.stdout.write(JSON.stringify(out));", PRESS.strip(), 1)
              .replace("/1606-", "/1613-").replace("native_control.native_advice.room_stop=", "native_control.paused_functions="))
    assert "paused_functions=" in script and "row.innerText" in script
    shots = card.SHOTS / "v2"
    shots.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(["node", "-e", script], text=True, capture_output=True, timeout=100, check=False, input=json.dumps({
        "fixture": fixture, "files": [str(card.FRONT / n) for n in [*card.FILES, "dcm-native-commission.js"]], "langs": card.LANGS,
        "control": CONTROL, "kinds": {"paused": {ROOM: now + 7200}, "ended": {ROOM: now - 5}, "none": {}}, "out": str(shots)}))
    assert result.returncode == 0, result.stderr[-1800:]
    out = json.loads(result.stdout)
    for lang in card.LANGS:
        line, _ = out[f"paused.{lang}"]
        assert any(char.isdigit() for char in line) and "{t}" not in line and "NaN" not in line, line
        assert not out[f"ended.{lang}"][0] and not out[f"none.{lang}"][0]
        assert "undefined" not in out[f"paused.{lang}"][1] and "paused_by_you" not in out[f"none.{lang}"][1]
    assert out["paused.nl"][0].startswith("Gepauzeerd op jouw verzoek tot ")
    assert len({out[f"paused.{lang}"][0] for lang in card.LANGS}) == len(card.LANGS)
    count, sending, refused, gone = out["press"]
    assert count == 2 and sending and gone and refused.endswith("Dat lukte niet. Probeer opnieuw.")
