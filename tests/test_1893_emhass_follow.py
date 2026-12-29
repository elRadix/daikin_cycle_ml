"""#1893: the heat pump follows the EMHASS plan, inside the limits of DCM."""
import json
import shutil
import subprocess
from copy import deepcopy
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from homeassistant.util import dt as dt_util

from custom_components.daikin_cycle_ml import emhass_bridge as api
from custom_components.daikin_cycle_ml import emhass_loop as loop
from custom_components.daikin_cycle_ml import emhass_setup as ui
from custom_components.daikin_cycle_ml import emhass_shared as shared
from custom_components.daikin_cycle_ml import native_decisions, native_room_plan, native_routes, plan_builder
from custom_components.daikin_cycle_ml.engine import dhw_best_time as best
from custom_components.daikin_cycle_ml.engine.native_action_facts import collect
from custom_components.daikin_cycle_ml.engine.native_feature_inventory import FeatureCopy
from custom_components.daikin_cycle_ml.engine.native_heat_plan import pause_stop, room_advice, room_release
from tests.test_1535_room_stop import FRAME
from tests import test_652_planner_card as card
from tests.test_1581_best_time import plan as best_time_plan
from tests.test_1581_best_time_card import render
from tests.test_1642_room_night import CONTROL, SENSOR, _playwright, blocked_case
from tests.test_877_emhass_bridge import T, clock, packets
from tests.test_emhass_loop import POWER, install
from tests.test_emhass_shared import CONFIG, DATA, MODEL, _with_history

STEP = 1800
MAPPING = dict(source="hp", house="home", step_seconds=STEP, fewer_starts=True)


# ---------- fewer starts ----------

def graph(**source):
    return {"sources": [{"id": "hp", "nominal_power": 1800, **source}], "storage": [{"id": "home"}]}


def learned(low):
    return {"house": {}, "heat_pump": {"carnot_efficiency": 0.4, "observed_input_low_w": low}}


@pytest.mark.parametrize(("source", "low", "added"), [
    ({}, None, {"startup_penalty": 0.1}),                                            # on/off by default
    ({"treat_as_semi_cont": False}, 450, {"min_power": 450, "startup_penalty": 0.1}),
    ({"treat_as_semi_cont": False, "min_power": 600}, 450, {"startup_penalty": 0.1}),
    ({"treat_as_semi_cont": False}, None, {}),                                       # no lowest power: no effect
    ({"treat_as_semi_cont": False}, 1800, {}),
    ({"startup_penalty": 0}, None, {}),                                              # the user's own choice
    ({"max_startups": 3}, None, {}),
])
def test_start_cost(source, low, added):
    new, diff = shared.overlay(graph(**source), MAPPING, learned(low))
    assert new["sources"][0] == {**graph(**source)["sources"][0], "carnot_efficiency": 0.4, **added}
    assert {k: v for k, v in diff.items() if k != "source.carnot_efficiency"} == {
        f"source.{k}": [None, v] for k, v in added.items()}
    # A connection that was saved before keeps exactly the fields its user reviewed.
    assert list(shared.overlay(graph(**source), {**MAPPING, "fewer_starts": False}, learned(low))[1]) == ["source.carnot_efficiency"]


def test_one_start_costs_the_same_in_every_grid():
    cost = {step: shared.start_cost({}, {"step_seconds": step}, {})["startup_penalty"] * step for step in (300, 900, 3600)}
    assert set(cost.values()) == {shared.START_COST_S}


# ---------- reading the plan ----------

def plan(*watts, tank=()):
    """Half-hour rows from T with the planned heating, and the planned tank power."""
    tank = [*tank, *[0] * (len(watts) - len(tank))]
    return [dict(start_utc=T + i * STEP, end_utc=T + (i + 1) * STEP, heating_watts=w, watts=w + t, tank_watts=t)
            for i, (w, t) in enumerate(zip(watts, tank, strict=True))]


def home(rows, **changes):
    options = {k: "r" for k in ("emhass_link", shared.GUARD, loop.ROOM, loop.DHW)}
    report = dict(status="captured", shared_status="ready", validation="matched", generated=T - 60, as_of=T,
                  mapping=dict(entry_id="e", revision="r"), plan=rows)
    mapping = dict(follow_room=True, execute_dhw=True, step_seconds=STEP)
    coordinator = SimpleNamespace(
        entry=SimpleNamespace(entry_id="e", options=options), emhass_report=report,
        emhass_active_bridge=SimpleNamespace(closed=False, cfg=dict(revision="r", shared=dict(mode="enrich", nco=True, mapping=mapping))))
    for path, value in changes.items():
        target = {"report": report, "options": options, "mapping": mapping, "bridge": coordinator.emhass_active_bridge.__dict__}[path]
        target.update(value)
    return coordinator


def asked(rows, **changes):
    return loop.room_plan(home(rows, **changes), T + 60, 3600, 2700)


def test_room_plan_needs_a_block_as_long_as_the_shortest_run_or_rest():
    assert asked(plan(900, 900, 900)) == "heat"
    assert asked(plan(900, 900)) is None                     # 59 minutes left, the shortest run is 60
    assert asked(plan(0, 0, 900)) == "rest"
    assert asked(plan(0, 900, 900)) is None
    assert asked(plan(20, 0)) == "rest"                      # solver noise is no heating
    gap = plan(0, 0, 0)
    del gap[1]
    assert asked(gap) is None
    assert asked([]) is None and asked(plan(900, 900, 900, 900)[1:]) is None     # nothing planned for now
    assert asked([{**plan(900)[0], "heating_watts": None}]) is None


@pytest.mark.parametrize("changes", [
    dict(options={loop.ROOM: None}), dict(options={shared.GUARD: "old"}), dict(options={"emhass_link": "new"}),
    dict(mapping={"follow_room": False}), dict(report={"status": "unavailable"}), dict(report={"validation": "changed"}),
    dict(report={"shared_status": "review"}), dict(report={"as_of": T - 121, "generated": T - 200}), dict(report={"generated": None}),
    dict(report={"mapping": dict(entry_id="other", revision="r")}), dict(report={"mapping": {}}), dict(bridge={"closed": True}),
])
def test_no_usable_plan_leaves_the_rules_of_dcm(changes):
    assert asked(plan(900, 900, 900), **changes) is None
    if "follow_room" not in changes.get("mapping", {}) and loop.ROOM not in changes.get("options", {}):
        assert loop.tank_start(home(plan(0, 0, tank=(900, 900)), **changes), T + 60, T, T + 86400) is None


def test_no_connection_at_all():
    assert loop.room_plan(SimpleNamespace(), T, 1, 1) is None


def test_tank_start_is_the_largest_block_of_the_day():
    rows = plan(*[0] * 8, tank=(900, 0, 600, 900, 900, 20, 0, 1500))
    coordinator = home(rows)
    assert loop.tank_start(coordinator, T, T, T + 86400) == T + 2 * STEP
    assert loop.tank_start(coordinator, T, T + 4 * STEP, T + 86400) == T + 7 * STEP     # that block started earlier
    assert loop.tank_start(coordinator, T, T + 86400, T + 2 * 86400) is None
    assert loop.tank_start(home(rows, mapping={"execute_dhw": False}), T, T, T + 86400) is None
    del rows[0]["tank_watts"]
    assert loop.tank_start(coordinator, T, T, T + 86400) is None


def test_the_tank_boost_needs_one_mapped_tank():
    for config, mapping in (("append", {"other_hp_loads": [3], "tank_load": 3}), ("enrich", {"other_hp_loads": [3, 4], "tank_load": 3})):
        coordinator = home(plan(0, tank=(900,)), mapping=mapping)
        coordinator.emhass_active_bridge.cfg["shared"]["mode"] = config
        assert loop.tank_window(coordinator, "e", "r", T + 60) is None


# ---------- Room start/stop ----------

PREFS = dict(house_settings=False, setpoint_entity="", setpoint_unit="auto", setpoint=21.0, hysteresis=0.5, min_on_minutes=60,
             min_off_minutes=45, only_above_turnover=False, turnover_fallback=5.0, frost_guard=-5.0)
ROOM = FeatureCopy(FRAME.entry, "room", native_routes.ROOM, "1", "x", True, frozenset(), tuple(PREFS.items()), (), zone=FRAME.zone)


def frame(room_c, planned=None, **changes):
    return replace(FRAME, **{"room_c": room_c, "outdoor_c": 8, "running": True, "elapsed_minutes": 90, "planned": planned, **changes})


def test_a_planned_rest_stops_from_the_target():
    advice = lambda *a, **k: room_advice(frame(*a, **k), (ROOM,), FRAME.observed)     # noqa: E731
    assert advice(21.2) == "keep_native" and advice(21.2, "rest") == "consider_stop"
    assert advice(21.0, "rest") == "keep_native"                                  # not above the target yet
    assert advice(21.2, "rest", elapsed_minutes=59) == "keep_native"              # the shortest run
    assert advice(21.2, "rest", outdoor_c=PREFS["frost_guard"]) == "defer_to_frost_protection"
    assert advice(21.6, "heat") == "consider_stop"                                # a warm room always stops
    assert pause_stop(frame(21.2, "rest", paused=True), PREFS) and not pause_stop(frame(21.2, paused=True), PREFS)


def test_planned_heating_ends_a_stop_below_the_target():
    held = 45 * 60
    assert room_release(frame(20.9), PREFS, held) == "" and room_release(frame(20.9, "heat"), PREFS, held) == "demand"
    assert room_release(frame(20.9, "heat"), PREFS, held - 1) == ""               # the shortest rest
    assert room_release(frame(21.0, "heat"), PREFS, held) == ""                   # so a planned rest never follows at once
    assert room_release(frame(20.4, "rest"), PREFS, held) == "demand"             # a cold room goes first
    assert room_release(frame(20.9, "rest", outdoor_c=PREFS["frost_guard"]), PREFS, 0) == "frost"
    assert room_advice(frame(20.9, "heat", running=False), (ROOM,), FRAME.observed) == "consider_start"


def test_the_frame_and_the_card_know_the_plan(monkeypatch):
    coordinator = home(plan(0, 0, 900))
    assert native_room_plan.room_planned(coordinator, (ROOM,), T) == "rest"
    assert native_room_plan.room_planned(coordinator, (), T) is None
    found = native_decisions.room_stop(frame(21.2, "rest"), (ROOM,), {"mode": "heating"})
    assert (found["planned"], found["stop_c"], found["target_c"]) == ("rest", 21.0, 21.0)
    assert "planned" not in native_decisions.room_stop(frame(21.2), (ROOM,), {"mode": "heating"})


# ---------- hot water ----------

ZONE = ZoneInfo("Europe/Brussels")
DAY = datetime(2026, 12, 7, tzinfo=ZONE).timestamp()
MODEL_COP = {"a": 2.0, "b": 0.08, "min_t": -10, "max_t": 20}


def water(monkeypatch, wish, *, times=(12,), now=DAY + 3600, **extra):
    monkeypatch.setattr(best, "cop_at", lambda model, t: 3.0)
    items = [{"weekday": "monday", "time_s": h * 3600} for h in times]
    return best.plan(items, days=[(DAY, "monday"), (DAY + 86400, "tuesday")], now=now, t_at=lambda ts: 5.0, model=MODEL_COP,
                     kwh_heat=6.0, zone=ZONE, wish=lambda first, last: next((t for t in wish if first <= t < last), None), **extra)


def test_hot_water_follows_the_planned_hour(monkeypatch):
    assert water(monkeypatch, [])["boost"] is None                                # DCM itself sees no reason
    moved = water(monkeypatch, [DAY + 15 * 3600 + 900])
    assert moved["boost"]["start"] == "15:00" and moved["compare"]["by"] == "emhass"
    night = water(monkeypatch, [DAY + 4 * 3600])
    assert night["boost"]["start"] == "04:00"                                     # outside the hours DCM compares itself
    same = water(monkeypatch, [DAY + 12 * 3600])
    assert same["boost"] is None and same["compare"]["by"] == "emhass" and same["reason"] == "no_gain"


def test_hot_water_checks_still_count(monkeypatch):
    wish = [DAY + 15 * 3600]
    for extra in (dict(draws=[(DAY + 13 * 3600, 2.0)]), dict(fits=lambda *_: False), dict(now=DAY + 14.99 * 3600, times=(20,))):
        found = water(monkeypatch, wish, **extra)
        assert found["boost"] is None and "by" not in found["compare"], extra
    # Each run looks at its own part of the day: a block of the second run does not move the first.
    assert water(monkeypatch, [DAY + 18 * 3600], times=(12, 18))["compare"]["best"] == "12:00"


def test_a_moved_run_is_not_put_back_for_the_price_of_that_run_alone(monkeypatch):
    moved = dict(times=(15,), moved=(DAY + 15 * 3600, DAY + 12 * 3600), solar={DAY + h * 3600: 0.0 for h in range(24)})
    assert water(monkeypatch, [], **moved)["stay"] is False
    assert "stay" not in water(monkeypatch, [DAY + 15 * 3600], **moved)


def test_no_saving_is_claimed_for_an_hour_emhass_chose(monkeypatch):
    move = water(monkeypatch, [DAY + 15 * 3600], price=lambda ts: 0.3)
    row = plan_builder._best_time({"move_plan": move})[DAY + 12 * 3600]
    assert row == {"start": DAY + 15 * 3600, "saving_cost": None, "saving_kwh": None}
    facts = collect(native_routes.HOT, "schedule_moved", {}, before=None, after=None, move={**move["boost"], "saving_kwh": -0.2})
    assert "saving_kwh" not in facts and facts["moved"] == "15:00"


# ---------- the wizard ----------

@pytest.fixture
async def wizard(hass, freezer, monkeypatch):
    coordinator = await _with_history(hass)
    clock(freezer, T)
    install(hass)
    run, packet = packets()
    for slot in packet["plan"]:
        slot.update(P_deferrable2=1200, P_deferrable3=1200, P_deferrable4=0)
    values = deepcopy(MODEL) | {"draw_profile": None}
    monkeypatch.setattr(ui, "model", AsyncMock(return_value=values))

    async def ask(config, **answers):
        replies = {shared.CONFIG: config, api.RUN: run, api.PLAN: packet}
        monkeypatch.setattr(api, "request", AsyncMock(side_effect=lambda h, c, path: replies[path]))
        return (await ui.review(hass, coordinator.entry, DATA | answers))[0]

    return SimpleNamespace(ask=ask, values=values, entry=coordinator.entry, hass=hass)


async def test_dcm_makes_the_plan(wizard):
    info = (await wizard.ask(CONFIG, planner="dcm", nco=True, execute_dhw=True))["shared"]
    assert info["mode"] == "monitor" and not info["nco"] and "execute_dhw" not in info["mapping"]
    own = (await wizard.ask(CONFIG, planner="custom", mode="monitor", dhw=False, nco=False, use_inputs=True))["shared"]
    assert own["mapping"]["use_inputs"] and "use_inputs" not in info["mapping"]


async def test_emhass_makes_the_plan(wizard):
    wizard.values["draw_profile"] = {"step_s": 1800, "profile": [0.1] * 48}
    cfg = await wizard.ask(CONFIG, planner="emhass", mode="legacy", dhw=False)
    info, mapping = cfg["shared"], cfg["shared"]["mapping"]
    assert info["mode"] == "enrich" and info["nco"] and info["profile"] and info["power"] == POWER
    assert mapping["follow_room"] and mapping["fewer_starts"] and mapping["execute_dhw"] and "proactive" not in mapping
    assert mapping["use_inputs"]                                   # prices and solar, where DCM has none (#1912)
    assert "source.startup_penalty" in info["original"]
    options = await ui.save(wizard.hass, wizard.entry, cfg)
    assert options[loop.ROOM] == options[loop.DHW] == options[loop.LOOP] == cfg["revision"]
    # The same answers later give the same fields: no new review is needed.
    assert shared.runtime(CONFIG, info, wizard.values, {})["status"] == "ready"
    assert loop.ROOM not in await ui.save(wizard.hass, wizard.entry, None)


async def test_emhass_without_one_tank_or_one_power_sensor(wizard):
    config = deepcopy(CONFIG)
    config["heat_topology"]["storage"].pop()
    config["heat_topology"]["flows"] = [{"from": "hp", "to": "home"}]
    wizard.hass.states.async_set(POWER, "unavailable")
    info = (await wizard.ask(config, planner="emhass"))["shared"]
    assert info["mode"] == "enrich" and "power" not in info
    assert not {"tank", "execute_dhw"} & info["mapping"].keys() and info["mapping"]["follow_room"]
    # The tank is there, but its use is not learned yet.
    assert not (await wizard.ask(CONFIG, planner="emhass"))["shared"]["profile"]


async def test_emhass_without_a_saved_topology(wizard):
    config = {k: v for k, v in CONFIG.items() if k != "heat_topology"}
    wizard.values["heat_pump"]["observed_input_low_w"] = 450
    wizard.values["heat_topology"] = {
        "sources": [{"id": "hp", "type": "heatpump", "nominal_power": 1800, "treat_as_semi_cont": False, "carnot_efficiency": 0.4}],
        "storage": [{"id": "house", "thermal_mass": 6, "min_temperatures": [20.0] * 48, "max_temperatures": [22.0] * 48}],
        "flows": [{"from": "hp", "to": "house"}]}
    info = (await wizard.ask(config, planner="emhass"))["shared"]
    assert info["mode"] == "append" and {"source.min_power", "source.startup_penalty"} <= info["original"].keys()


async def test_own_choice_is_checked(wizard):
    for wrong in (dict(follow_room=True, nco=False), dict(fewer_starts=True, mode="monitor", dhw=False, nco=False)):
        with pytest.raises(ValueError, match="room and start"):
            await wizard.ask(CONFIG, **wrong)


# ---------- the card ----------

BROWSER = r"""
const {chromium}=require("playwright"), fs=require("fs"), D=JSON.parse(fs.readFileSync(0,"utf8"));
(async()=>{
  const b=await chromium.launch(), p=await b.newPage(), out={};
  for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
  for (const lang of D.langs) out[lang]=await p.evaluate(({D,lang})=>D.steps.map(stop=>{
    document.body.replaceChildren();
    const el=document.body.appendChild(document.createElement("daikin-planner-card")), fixture=structuredClone(D.fixture);
    fixture.states[D.control].attributes.native_control.native_advice.room_stop=stop;
    fixture.states["sensor.dcm_emhass"]={state:"captured",attributes:{bridge:D.bridge}};
    fixture.entities["sensor.dcm_emhass"]={...fixture.entities[D.control],translation_key:"emhass"};
    el.setConfig({default_tab:"emhass",language:lang});
    el.hass={...fixture,language:lang,connected:true,user:{id:"a",is_admin:true},callWS:async()=>({})};
    return [...el.shadowRoot.querySelectorAll("[data-em-rooms]")].map(x=>x.textContent).join("|")
      +(el.shadowRoot.textContent.includes("undefined")?"undefined":"");
  }),{D,lang});
  process.stdout.write(JSON.stringify(out));
  await b.close();
})().catch(e=>{console.error(e);process.exit(1)});
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_the_card_says_what_emhass_plans():
    room = native_routes.ROOM
    fixture = blocked_case("missing_or_ambiguous_feedback")
    fixture["states"][CONTROL]["attributes"].update(blueprints={}, blueprint_catalog={}, native_control=dict(
        mode="off", phase="shadow", planner_api=1, requested_modes={room: "act"}, function_modes={room: "act"},
        functions={room: "idle"}, function_backends={room: "onecta"}, native_advice={"decisions": {room: "no_opportunity"}}))
    stop = dict(wait=None, on_below_c=20.5, stop_c=21.0, target_c=21.2, rest_min=45, run_min=60)
    fixture["states"][SENSOR]["last_updated"] = dt_util.utcnow().isoformat()
    now = dt_util.utcnow().timestamp()
    bridge = dict(status="captured", generated=now - 60, mapping={}, plan=[dict(start_utc=now - 60, end_utc=now + 1740, watts=900)])
    data = json.dumps(dict(fixture=fixture, bridge=bridge, control=CONTROL, langs=card.LANGS, files=[str(card.FRONT / n) for n in card.FILES],
                           steps=[stop, stop | {"planned": "rest"}, stop | {"planned": "heat"}]), default=str)
    run = subprocess.run(["node", "-e", BROWSER], input=data, capture_output=True, text=True, timeout=60, check=False)
    assert run.returncode == 0, run.stderr[-800:]
    for lang, (none, rest, heat) in json.loads(run.stdout.replace("\xa0", " ")).items():
        point = "." if lang == "en" else ","
        assert none == "" and "EMHASS" in rest and f"21{point}0 °C" in rest and "EMHASS" in heat and f"21{point}2 °C" in heat, lang


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_the_best_time_names_who_chose_it():
    chosen = best_time_plan()
    chosen["compare"]["by"] = "emhass"
    for before, after in zip(render(*[(best_time_plan(), lang, False) for lang in card.LANGS])["html"],
                             render(*[(chosen, lang, False) for lang in card.LANGS])["html"], strict=True):
        assert "EMHASS" not in before and after.count("EMHASS") == 1
