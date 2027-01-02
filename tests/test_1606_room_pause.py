"""#1606: Room start/stop learns how fast the room cools and warms up, and skips a stop that is too short.

The fixture is one real home with fan coils: two days with a wide margin, and the
night in which three stops in a row lasted 46 minutes with a narrow one.
"""
from __future__ import annotations

import json
import subprocess
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS

import aiosqlite
import pytest

from custom_components.daikin_cycle_ml import dhw_room_tracker as tracker
from custom_components.daikin_cycle_ml import native_profiles as profiles
from custom_components.daikin_cycle_ml.engine import room_pause as rp
from custom_components.daikin_cycle_ml.engine.native_heat_plan import room_advice, stop_review
from custom_components.daikin_cycle_ml.native_decisions import room_stop
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from custom_components.daikin_cycle_ml.native_routes import room_learned
from tests import test_652_planner_card as card
from tests.test_1535_room_stop import FRAME, home, room
from tests.test_1474_browser import CONTROL, PRELUDE, SENSOR, blocked_case
from tests.test_efficiency_native_card import _playwright

DATA = json.loads((Path(__file__).parent / "fixtures/room_pauses_1606.json").read_text())
POINTS = [(t * 60.0, v) for t, v in DATA["points"]]
HEATING, WATER = ([(a * 60.0, b * 60.0) for a, b in DATA[kind]] for kind in ("heating", "water"))
NOW = POINTS[-1][0]
HOME = rp.learn(POINTS, HEATING, WATER, NOW)
NARROW = dict(room_c=21.9, target_c=21.5, hysteresis_k=0.3, rest_min=45, run_min=60)


def test_the_real_home_cools_fast():
    assert (len(HOME.pauses), len(HOME.runs)) == (10, 7)          # the runs after hot water do not count
    assert HOME.pauses[-1] == (48.0, (4, 4, 9, 9, 13, 13, 19, 19, 26, 26, 35, 35, 48, 48))        # 21.9 -> 20.5
    found = rp.review(HOME, **NARROW)
    assert (found["wait"], found["cool_min"], found["warm_min"], found["on_below_c"]) == ("rest", 17, 41, 21.2)
    # With the narrow margin DCM finds the same limit that fits this home by hand: 21.5 + 1.0.
    assert found["stop_c"] == 22.5
    assert rp.review(HOME, **{**NARROW, "room_c": 22.5})["wait"] is None
    assert rp.review(HOME, **{**NARROW, "room_c": 21.8})["wait"] is None          # not warm yet
    wide = rp.review(HOME, **{**NARROW, "room_c": 22.6, "hysteresis_k": 1.0, "rest_min": 60})
    assert (wide["wait"], wide["stop_c"], wide["cool_min"], wide["rest_ok"], wide["warm_min"], wide["run_ok"]) == (None, 22.5, None, True, None, True)


def test_a_home_that_warms_up_fast_gets_no_short_runs():
    steady, fast = (120.0, (50.0,) * 10), (90.0, tuple(range(4, 84, 5)))     # 60 min for 1.3 K
    found = rp.review(rp.Learned((steady,) * 3, (fast,) * 3), **NARROW)
    assert (found["wait"], found["warm_min"], found["stop_c"]) == ("run", 34, 22.5)
    faster = (90.0, (5.0,) * 40)
    assert rp.review(rp.Learned((steady,) * 3, (faster,) * 3), **NARROW)["stop_c"] == 22.8     # the ceiling
    assert rp.review(rp.Learned((steady,) * 3, (faster,) * 3), **{**NARROW, "room_c": 22.8})["wait"] is None


def test_slow_emitters_and_little_history_stop_as_before():
    """Floor heating: hours to cool and to warm up, so the narrow margin is fine."""
    hour, points, value = 3600.0, [], 21.0
    for step in range(0, 72 * 4):                                 # 12 h on, 6 h off, 0.1 K an hour up and 0.2 K down
        value += 0.025 if step * hour / 4 % (18 * hour) < 12 * hour else -0.05
        points.append((step * hour / 4, round(value, 2)))
    runs = [(k * 18 * hour, (k * 18 + 12) * hour) for k in range(4)]
    floor = rp.review(rp.learn(points, runs, [], 72 * hour), **NARROW)
    assert (floor["wait"], floor["stop_c"], floor["rest_ok"], floor["run_ok"]) == (None, 21.8, True, True)

    fast, slow, short = (60.0, (5.0,) * 10), (60.0, (50.0,) * 2), (25.0, (20.0,))
    for pauses in ((fast,) * 2, (fast,) * 2 + (short,) * 5, (fast, slow, slow, slow)):
        assert rp.review(rp.Learned(pauses), **NARROW)["wait"] is None
    assert rp.review(rp.Learned(), **NARROW)["rest_ok"] is False
    points = [(0.0, 21.0), (3000.0, None), (6000.0, 20.0), (9000.0, 21.0)]
    assert rp.learn(points, [(0, 2900), (8000, 9000)], [], 9000).pauses == ()     # the sensor was away
    assert rp.learn([], [(0, 2900), (8000, 9000)], [], 9000) == rp.Learned()
    assert rp.learn(points, [(0, 100), (500, 900), (200, 300)], [], 9000) == rp.Learned()     # the unit's own cycling


def test_room_control_waits_and_then_stops(hass):
    s = home(hass)
    item = replace(room(s, setpoint=21.5), entry="one")
    warm = replace(FRAME, room_c=21.9)
    assert room_advice(warm, (item,), 100) == "consider_stop"             # nothing learned yet: as before
    known = replace(warm, learned=HOME)
    assert room_advice(known, (item,), 100) == "keep_native"
    found = stop_review(known, dict(item.inputs))
    assert room_advice(replace(known, room_c=found["stop_c"]), (item,), 100) == "consider_stop"
    assert room_stop(known, (item,), {"mode": "heating"}) == found and found["wait"] == "rest"
    assert room_stop(known, (item,), {"mode": "dhw"})["wait"] is None
    assert room_stop(known, (), {"mode": "heating"}) is None
    follow = replace(room(s, follow_room_setpoint=True), entry="one")
    assert stop_review(known, dict(follow.inputs)) is None                # no setpoint, no advice


async def test_the_history_of_an_existing_home_is_used(hass):
    async def reader(_hass, _entity, _stats, start):
        return [p for p in POINTS if p[0] >= start]

    hass.states.async_set("sensor.room", "21.8", {"unit_of_measurement": "°C", "device_class": "temperature"})
    coordinator = NS(indoor_temp_entity="sensor.room", data=None)
    usage = tracker.DhwRoom(hass, coordinator, reader)
    coordinator.dhw_tank = NS(water_off=lambda now: None, room=usage)
    async with aiosqlite.connect(":memory:") as conn:
        await conn.execute("CREATE TABLE cycles (start_ts REAL, end_ts REAL, mode TEXT, buh_used INTEGER)")
        await conn.executemany("INSERT INTO cycles VALUES (?,?,?,0)", [(*r, "heating") for r in HEATING] + [(*r, "dhw") for r in WATER])
        await usage.async_update(conn, NOW + 60)
        assert room_learned(coordinator) == HOME
        coordinator.indoor_temp_entity = None
        await usage.async_update(conn, NOW + 120)
    assert room_learned(coordinator) == rp.Learned() == room_learned(NS())


LINE = PRELUDE + r"""
    const out={};
    for (const [kind,found] of Object.entries(D.kinds)) for (const lang of D.langs) {
      D.fixture.states[D.control].attributes.native_control.native_advice.room_stop=found;
      await p.setViewportSize({width:390,height:1024});
      out[kind+"."+lang]=await p.evaluate(({D,lang})=>{
        document.body.replaceChildren();
        const el=window.el=document.body.appendChild(document.createElement("daikin-planner-card"));
        el.setConfig({default_tab:"control",language:lang});
        el.hass={...D.fixture,language:lang,connected:true,user:{id:"a",is_admin:false},callWS:async()=>({})};   // #1828: without settings the row itself unfolds
        const row=el.shadowRoot.querySelector('[data-pc-feature="room_temp_climate_start_stop"]');
        row.querySelectorAll("details").forEach(d=>d.open=true);
        return ["wait","learned"].map(k=>row.querySelector("[data-pc-room-"+k+"]")?.innerText||"");
      },{D,lang});
      if(lang==="nl") await p.locator('[data-pc-feature="room_temp_climate_start_stop"]').screenshot({path:D.out+"/1606-"+kind+".png"});
    }
    process.stdout.write(JSON.stringify(out));
"""
LINE += r"""
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exit(1)});
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_planner_says_why_the_heating_stays_on():
    fixture = blocked_case("missing_or_ambiguous_feedback")
    now = int(time.time())
    fixture["states"][SENSOR]["last_updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    kinds = {"rest": rp.review(HOME, **NARROW), "slow": rp.review(HOME, **{**NARROW, "hysteresis_k": 1.0, "rest_min": 60}),
             "run": {**rp.review(HOME, **NARROW), "wait": "run"}, "none": rp.review(rp.Learned(), **NARROW),
             "both": {**rp.review(HOME, **NARROW), "wait": None, "cool_min": 150}}
    fixture["states"][CONTROL]["attributes"].update(blueprints={}, blueprint_catalog={}, native_control=dict(
        mode="off", phase="shadow", planner_api=1, requested_modes={ROOM: "act"}, function_modes={ROOM: "act"},
        functions={ROOM: "idle"}, function_backends={ROOM: "onecta"}, native_advice={"decisions": {ROOM: "no_opportunity"}}))
    shots = card.SHOTS / "v2"
    shots.mkdir(parents=True, exist_ok=True)
    files = [str(card.FRONT / n) for n in [*card.FILES, "dcm-native-commission.js"]]
    result = subprocess.run(["node", "-e", LINE], text=True, capture_output=True, timeout=100, check=False, input=json.dumps(
        {"fixture": fixture, "files": files, "langs": card.LANGS, "control": CONTROL, "kinds": kinds, "out": str(shots)}))
    assert result.returncode == 0, result.stderr[-1800:]
    out = json.loads(result.stdout)
    for lang in card.LANGS:
        dot = "." if lang == "en" else ","
        for kind, line, parts in (("rest", 0, ("17 min", "45 min", f"21{dot}2 °C", f"22{dot}5 °C")), ("run", 0, ("41 min", "60 min", f"22{dot}5 °C")),
                                  ("slow", 1, ("60 min", f"20{dot}5 °C", f"22{dot}5 °C")), ("both", 1, (f"2{dot}5", "41 min"))):
            text = out[f"{kind}.{lang}"]
            assert all(part in text[line] for part in parts) and not text[1 - line], (kind, lang, text)
        assert out[f"none.{lang}"] == ["", ""]
    assert len({text[0] or text[1] for text in out.values()}) == 4 * len(card.LANGS) + 1
