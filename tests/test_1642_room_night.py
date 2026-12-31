"""#1642: a lower target at night for Room start/stop.

Seen on a real home: a clock gave the rooms their night target during a heating run.
Their valves closed while the heat pump was still making heat.
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest
from homeassistant.util import dt as dt_util

from custom_components.daikin_cycle_ml import binary_sensor, native_enrollment, native_observation, native_room_night as night
from custom_components.daikin_cycle_ml import native_profiles as profiles
from custom_components.daikin_cycle_ml.engine import control_tracker, room_night
from custom_components.daikin_cycle_ml.engine.native_heat_plan import room_advice, room_release, room_target, stop_review
from custom_components.daikin_cycle_ml.engine.room_pause import Learned
from custom_components.daikin_cycle_ml.native_autonomy import Autonomous
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from custom_components.daikin_cycle_ml.native_provider import Blocked
from tests import loop_clock, test_652_planner_card as card
from tests.test_1086_live_provider import blueprint, call, pilot, real_reload  # noqa: F401
from tests.test_1086_profiles import edit
from tests.test_1474_browser import CONTROL, PRELUDE, SENSOR, blocked_case
from tests.test_1535_room_stop import FRAME, PREFS, home, room
from tests.test_1606_room_pause import HOME
from tests.test_efficiency_native_card import _playwright

BRUSSELS = ZoneInfo("Europe/Brussels")
SET = {"night_hours": "22:00-06:00", "night_setpoint": 20.5}
ROOM_VALUES = {**SET, "hysteresis": 0.5, "follow_room_setpoint": True, "setpoint": 21}


@pytest.fixture
def brussels():
    before = dt_util.DEFAULT_TIME_ZONE
    dt_util.set_default_time_zone(BRUSSELS)
    yield
    dt_util.set_default_time_zone(before)


def test_the_lower_target_counts_only_at_night():
    assert room_night.hours("22:00-06:00") == (1320, 360)
    assert [room_night.since(SET, m) for m in (1319, 1320, 0, 359, 360, None)] == [None, 0, 120, 479, None, None]
    assert [room_night.lowered(SET, 21.5, m) for m in (1319, 1320, 359, 360)] == [21.5, 20.5, 20.5, 21.5]
    assert room_night.lowered(SET, 19.0, 0) == 19.0                       # the night never raises the target
    assert room_night.lowered({**SET, "night_hours": "off"}, 21.5, 0) == 21.5 == room_night.lowered({}, 21.5, 0)
    assert room_night.valid({}) and room_night.valid(SET)
    for bad in ({"night_hours": "22:00"}, {"night_hours": "22:00-22:00"}, {"night_hours": None}, {"night_setpoint": 14},
                {"night_setpoint": 20.3}, {"night_setpoint": True}, {"night_setpoint": float("nan")}):
        assert not room_night.valid({**SET, **bad}), bad


async def test_room_control_steers_to_the_night_target(hass):
    s = home(hass)
    day = dict(follow_room_setpoint=True, hysteresis=0.5)
    item, plain = replace(room(s, **day, **SET), entry="one"), replace(room(s, **day), entry="one")
    warm = replace(FRAME, room_c=21.3, target_c=21.5, minute=1319)
    assert room_advice(warm, (item,), 100) == "keep_native"               # 21:59
    late = replace(warm, minute=1320)
    assert room_advice(late, (item,), 100) == "consider_stop"             # 22:00: 21.3 is over 20.5 + 0.5
    assert room_advice(late, (plain,), 100) == "keep_native"
    prefs = dict(item.inputs)
    assert (room_target(late, prefs), room_target(replace(late, target_c=None), prefs)) == (20.5, None)
    assert stop_review(late, prefs)["stop_c"] == 21.0
    held = {**PREFS, **SET, "setpoint": 21.5, "hysteresis": 0.5}
    cool = replace(late, room_c=20.4, running=False)
    assert room_release(cool, held, 9999) == ""                           # above 20.0 the stop goes on
    assert room_release(replace(cool, minute=360), held, 9999) == "demand"          # 06:00: the day target again


async def test_saved_settings_and_permits_stay_as_they_were(hass):
    s = home(hass)
    before, off = room(s), room(s, night_hours="off", night_setpoint=18)
    assert before == off and not {"night_hours", "night_setpoint"} & set(dict(before.inputs))
    assert dict(room(s, **SET).inputs)["night_hours"] == "22:00-06:00"
    for bad in ({"night_hours": "late"}, {"night_setpoint": 40}):
        with pytest.raises(Blocked, match="invalid_preferences"):
            room(s, **{**SET, **bad})
    source = profiles.Source(s.entry.entry_id, s.cycle.entity_id, "scope", None)
    row = profiles.present({ROOM: source}, dict(profiles={}, revision=1))[0]["profiles"][ROOM]
    assert (row["values"]["night_hours"], row["values"]["night_setpoint"]) == ("off", 20)
    assert row["fields"]["night_setpoint"]["grid"] == (15, 26, 0.5)


def test_explicit_night_disable_requires_current_authority():
    from custom_components.daikin_cycle_ml.native_runtime import _night_disabled

    status = dict(function_modes={ROOM: "act"}, paused_functions={}, stopping_functions=[], recovery_pending=False)
    current = dict(mode="act", values={"night_hours": "off"})
    saved = {ROOM: dict(current=current)}
    room = dict(enrolled=True, effective="advise", values={"night_hours": "off"})
    rows = {ROOM: room}
    assert _night_disabled(saved, rows, None, status)
    assert not _night_disabled(saved, rows, {"phase": "waiting"}, status)
    for invalid in ({}, {ROOM: {"previous": current}}, {ROOM: {"current": dict(mode="act", values={})}},
                    {ROOM: {"current": dict(current, values=SET)}}, {ROOM: {"current": dict(current, mode="ask")}}):
        assert not _night_disabled(invalid, rows, None, status)
    for change in (dict(enrolled=False), dict(reason="binding_changed"), dict(effective="off"),
                   dict(stopping=True), dict(values=SET)):
        assert not _night_disabled(saved, {ROOM: dict(room, **change)}, None, status)
    for change in (dict(function_modes={ROOM: "advise"}), dict(paused_functions={ROOM: 1}),
                   dict(stopping_functions=[ROOM]), dict(recovery_pending=True)):
        assert not _night_disabled(saved, rows, None, dict(status, **change))


@pytest.mark.parametrize("transition", ["same", "unrelated", "missing_before", "missing_after", "unavailable",
                                         "entry", "map", "controls", "paused", "inhibited", "direct"])
def test_night_confirmation_source_events_do_not_refresh_old_proof(transition):
    from custom_components.daikin_cycle_ml.native_runtime import NativeRuntime

    runtime = NativeRuntime.__new__(NativeRuntime)
    runtime.status = {"room_night_disabled": True, "room_night_confirmed_at": 10.0}
    runtime._night_revision = 0
    runtime._publish_night_proof = lambda: None
    runtime.current = lambda: True
    runtime.task = NS(done=lambda: False)
    runtime.notifications = NS(pauses=NS(active=lambda _: {ROOM: 1} if transition == "paused" else {}))
    runtime.inhibit = transition == "inhibited"
    before = NS(state="heating", attributes={"configured_entry_id": "same", "entity_map": {"room": "a"},
                                             "controls": {"p1p2": "a"}})
    after = NS(state=before.state, attributes=dict(before.attributes))
    if transition == "unrelated":
        after.attributes["temperature"] = 22
    elif transition == "missing_before":
        before = None
    elif transition == "missing_after":
        after = None
    elif transition == "unavailable":
        after.state = "unavailable"
    elif transition == "entry":
        after.attributes["configured_entry_id"] = "other"
    elif transition == "map":
        after.attributes["entity_map"] = {"room": "b"}
    elif transition == "controls":
        after.attributes["controls"] = {"p1p2": "b"}
    event = None if transition == "direct" else NS(data={"old_state": before, "new_state": after})
    runtime.schedule(event)
    retained = transition in ("same", "unrelated", "direct")
    assert runtime.status["room_night_disabled"] is retained
    assert runtime.status["room_night_confirmed_at"] == (10.0 if retained else None)
    assert runtime._night_revision == (0 if retained else 1)
    assert runtime.dirty


class Home:
    """One installation: its state survives a restart of DCM, its routes do not."""

    def __init__(self, monkeypatch, values=ROOM_VALUES, effective="act", mode="act"):
        self.reading, self.route, self.saves = ("heat",), object(), 0
        self.rows, self.mode = {ROOM: dict(values=dict(values), effective=effective)}, mode
        self.state = control_tracker.new_state()
        monkeypatch.setattr(night, "observe", self.observe)

    def observe(self, _hass, _route, _now):
        if self.reading is None:
            raise Blocked("untrusted_feedback")
        return self.reading, 0

    def note(self, key, value):
        self.state[key] = value
        self.saves += 1

    def at(self, text, monkeypatch):
        stamp = datetime.fromisoformat(text).replace(tzinfo=BRUSSELS).timestamp()
        monkeypatch.setattr(night.time, "time", lambda: stamp)
        self.coordinator = NS(data=None, room_night=getattr(getattr(self, "coordinator", None), "room_night", None))
        routes = {} if self.route is None else {ROOM: self.route}
        runtime = NS(tracker=NS(state=self.state, note=self.note, coordinator=self.coordinator), hass=None, live=NS(routes=routes))
        found = night.update(runtime, self.rows, {ROOM: self.mode}, {"room_setpoint_c": 21.5, "room_setpoint_source": "entity", "outdoor_c": getattr(self, "outdoor", None)})
        assert found is self.coordinator.room_night
        return found and found["phase"]

    def restart(self):
        self.state = control_tracker.normalize(json.loads(json.dumps(self.state)))


@pytest.mark.usefixtures("brussels")
def test_the_rooms_wait_until_heating_is_off(monkeypatch):
    house = Home(monkeypatch)
    at = lambda text: house.at(text, monkeypatch)                          # noqa: E731
    assert at("2026-12-24T21:59:59") == "day"
    assert at("2026-12-24T22:00:00") == "waiting" == at("2026-12-25T00:30:00")       # the run goes on
    house.reading = None
    assert at("2026-12-25T01:00:00") == "waiting"                           # no proof
    house.reading, route, house.route = ("off",), house.route, None
    assert at("2026-12-25T01:01:00") == "waiting"                           # nothing connected
    house.route = route
    assert at("2026-12-25T01:02:00") == "night" and house.saves == 1
    house.restart()
    house.reading = ("heat",)
    assert at("2026-12-25T03:00:00") == "night" and house.saves == 1        # a restart and a new run
    assert at("2026-12-25T05:59:59") == "night"
    assert at("2026-12-25T06:00:00") == "day"
    assert at("2026-12-25T22:00:00") == "waiting"                           # the next night starts again
    house.reading = ("off",)
    assert at("2026-12-25T22:01:00") == "night" and house.saves == 2


@pytest.mark.usefixtures("brussels")
@pytest.mark.parametrize("evening,morning", [("2026-10-24", "2026-10-25"), ("2027-03-27", "2027-03-28")])
def test_the_night_in_which_the_clock_changes(monkeypatch, evening, morning):
    house = Home(monkeypatch)
    house.reading = ("off",)
    assert house.at(evening + "T23:00:00", monkeypatch) == "night"
    house.reading = ("heat",)
    assert [house.at(f"{morning}T{t}:00", monkeypatch) for t in ("01:30", "03:30", "05:59", "06:00")] == ["night"] * 3 + ["day"]


@pytest.mark.usefixtures("brussels")
def test_no_night_below_the_turnover_limit(monkeypatch):
    """#1906: in the cold heating runs on. The rooms must not stay low, and Comfort trim may warm the water."""
    gate = {**ROOM_VALUES, "only_above_turnover": True, "turnover_fallback": 6}
    assert [room_night.lowered(gate, 21.5, 0, t) for t in (6, 5.6, 5.5, -7, None)] == [20.5, 20.5, 21.5, 21.5, 20.5]
    assert room_night.lowered({**gate, "only_above_turnover": False}, 21.5, 0, -7) == 20.5
    cold = replace(FRAME, room_c=20.4, target_c=21.5, minute=0, outdoor_c=3)
    assert (room_target(cold, gate), room_target(replace(cold, outdoor_c=8), gate)) == (21.5, 20.5)
    house = Home(monkeypatch, gate)

    def at(clock, outdoor, reading):
        house.outdoor, house.reading = outdoor, (reading,)
        return house.at(f"2026-12-25T{clock}:00", monkeypatch), night.lowers(house.coordinator)

    assert at("00:00", 8, "off") == ("night", 20.5)
    assert at("01:00", 5.6, "off") == ("night", 20.5)
    assert at("02:00", 5.5, "heat") == ("cold", None)
    assert house.coordinator.room_night["advice"] is None
    assert at("02:10", 5.9, "heat") == ("cold", None) == at("02:20", 6, "off")      # no switching around the limit
    house.restart()
    assert at("03:00", 6.1, "heat") == ("cold", None) == at("03:30", 9, "off")      # #1977: a cold night stays cold
    assert at("06:00", 3, "heat") == ("day", None)


def test_what_the_night_brings_in_this_home():
    # 0.1 K every 20 min down (0.3 K/h) and every 5 min up (1.2 K/h).
    pause, run = (120.0, tuple(20.0 * n for n in range(1, 7))), (90.0, tuple(5.0 * n for n in range(1, 11)))
    known = Learned((pause,) * 3, (run,) * 3)
    tell = lambda learned=known, target=21.5, ua_kw_k=0.2, cop=4.0, **values: room_night.advice(      # noqa: E731
        {**ROOM_VALUES, **values}, target, learned, ua_kw_k=ua_kw_k, cop=cop)
    # 8 h: 2.4 K would be possible, so the room reaches 20.0 (20.5 - 0.5). 1.5 K at 1.2 K/h = 75 min.
    # K x h: 1.0 x 3.33 / 2 down + 1.0 x 4.67 low + 1.0 x 1.25 / 2 up = 6.96; x 0.2 kW/K / COP 4 = 0.35 kWh electric.
    assert tell() == {"day_c": 21.5, "warm_min": 75, "ready": "07:15", "saved_kwh": 0.3}
    assert (tell(ua_kw_k=None)["saved_kwh"], tell(cop=None)["saved_kwh"], tell(cop=None)["ready"]) == (None, None, "07:15")
    slow = Learned(((600.0, (100.0, 200.0, 600.0)),) * 3, known.runs)     # floor heating: 0.03 K/h, 0.24 K in a night
    assert (tell(slow)["warm_min"], tell(slow)["ready"]) == (0, None)
    crawl = Learned(known.pauses, ((400.0, (100.0, 200.0, 400.0)),) * 3)    # 0.045 K/h: no useful time
    assert (tell(crawl)["warm_min"], tell(crawl)["ready"]) == (None, None)
    assert tell(Learned(known.pauses))["warm_min"] is None and tell(Learned(known.pauses))["saved_kwh"] == 0.3
    for nothing in (dict(learned=Learned()), dict(learned=Learned((pause,) * 2, known.runs)), dict(target=None),
                    dict(target=20.5), dict(night_hours="off")):
        assert tell(**nothing) is None
    assert tell(HOME, ua_kw_k=0.2)["warm_min"] > 0                          # the real home of #1606


def test_the_measured_heat_loss_and_cop():
    history = {"hours": [{"el": 1.0, "cop": 5.0}, {"el": 3.0, "cop": 3.0}, {"el": 0.0, "cop": 9.0}, {"el": 1.0, "cop": None}]}
    fit = {"published": True, "ua_w_k": 210}
    assert night.measured(NS(_heat_loss=fit, observation_history=history)) == (0.21, 3.5)
    assert night.measured(NS(_heat_loss={**fit, "published": False})) == (None, None) == night.measured(NS())


@pytest.mark.parametrize("state,shown", [("protect_tank_reserve", "act"), ("scheduled_reheat_overlap", "act"), ("idle", "act"),
                                         ("binding_changed", "advise"), ("owner_lost", "advise"), (None, "advise")])
def test_a_waiting_function_keeps_its_mode(state, shown):
    """Seen on a real installation: Automatic, but shown as Advise while the hot-water reserve went first."""
    row = {"enrolled": True, "stopping": False, "mode": "act", "effective": "advise"}
    assert native_enrollment.mode(row, state) == shown
    assert native_enrollment.mode({**row, "enrolled": False}, state) == "advise"


@pytest.mark.usefixtures("brussels")
def test_the_score_of_past_days_uses_the_target_of_that_hour():
    values = dict(PREFS, setpoint=21.5, hysteresis=0.5, **SET)
    hour = lambda clock: dict(room=21.3, t_out=9, ts=datetime(2026, 12, 24, clock, tzinfo=BRUSSELS).timestamp())      # noqa: E731
    assert [native_observation._direction(ROOM, hour(clock), values, None) for clock in (21, 22, 5, 6)] == [0, -1, -1, 0]


@pytest.mark.usefixtures("brussels")
def test_signal_messages_and_comfort_trim(monkeypatch):
    house, stamp = Home(monkeypatch), "2026-12-25T00:30:00"
    sensor = binary_sensor.DaikinCycleMLBinarySensor.__new__(binary_sensor.DaikinCycleMLBinarySensor)
    sensor._key, auto = "night_target", {"room_setpoint_c": 21.5}

    def signal():
        sensor.coordinator = house.coordinator
        return sensor.is_on

    house.at(stamp, monkeypatch)
    assert signal() is False
    row = next(row for row in binary_sensor.BINARY_SENSOR_DEFS if row["key"] == "night_target")
    assert row["attr_fn"](None, house.coordinator) == {"phase": "waiting", "night_c": 20.5, "from": "22:00", "until": "06:00"}
    assert row["state_fn"](None, house.coordinator) is False and row["enabled_default"] is False
    # DCM itself steers to the night target from the first minute, so its messages name it.
    assert night.lowered_auto(auto, house.coordinator) == {"room_setpoint_c": 20.5}
    assert night.lowered_auto({"room_setpoint_c": 19}, house.coordinator) == {"room_setpoint_c": 19}
    assert night.lowered_auto({}, house.coordinator) == {"room_setpoint_c": 20.5}

    def veto(step):
        site = NS(room_target=lambda: 21.5, runtime=NS(tracker=NS(coordinator=house.coordinator), water_first=False), wanted=NS(magnitude=step),
                  before=NS(offset=NS(magnitude=0)), plan=NS(preferences=[NS(spec=NS(name="target_temp"), value=21.5)],
                                                          limits=[NS(name="deadband", value=.3), NS(name="cooldown_hours", value=1)]))
        return Autonomous.veto(site)

    assert (veto(1), veto(-1)) == ("night_setback", None)
    house.reading = ("off",)
    house.at(stamp, monkeypatch)
    assert signal() is True
    house.at("2026-12-25T12:00:00", monkeypatch)
    assert signal() is False and veto(1) is None and night.lowered_auto(auto, house.coordinator) is auto
    house.mode = "advise"                                                   # nobody steers to it yet
    house.at(stamp, monkeypatch)
    assert veto(1) is None
    for rows in (dict(values=dict(ROOM_VALUES), effective="off"), dict(values={**SET, "night_hours": "off"}, effective="act")):
        house.rows = {ROOM: rows}
        assert house.at(stamp, monkeypatch) is None and signal() is None
        assert row["attr_fn"](None, house.coordinator) == {}


BROWSER = PRELUDE + r"""
    const out={};
    for (const lang of D.langs) {
      await p.setViewportSize({width:390,height:1024});
      out[lang]=await p.evaluate(({D,lang})=>D.steps.map(step=>{
        document.body.replaceChildren();
        const el=window.el=document.body.appendChild(document.createElement("daikin-planner-card"));
        el.setConfig({default_tab:"control",language:lang});
        D.fixture.states[D.control].attributes.native_control.native_advice.room_night=step;
        el.hass={...D.fixture,language:lang,connected:true,user:{id:"a",is_admin:false},callWS:async()=>({})};   // #1828: without settings the row itself unfolds
        const row=el.shadowRoot.querySelector('[data-pc-feature="room_temp_climate_start_stop"]');
        return row.querySelector("[data-pc-room-night]")?.innerText||"";
      }),{D,lang});
      out["stay."+lang]=await p.evaluate(({D,control,lang})=>{
        const el=window.el, state=structuredClone(D.fixture.states[control]);
        state.attributes.native_control.native_advice.room_night=D.steps[1];
        state.last_updated="2026-12-25T03:00:00Z";
        const old=el.hass;
        el.hass={...old,states:{...old.states,[control]:state}};
        const text=[...el.shadowRoot.querySelectorAll("[data-pc-night-tip]")].map(e=>e.textContent);
        el.hass=old;
        return text;
      },{D,control:D.control,lang});
      out["ready."+lang]=await p.evaluate(({D,control})=>D.ready.map((step,i)=>{      // #1923
        const el=window.el, old=el.hass, state=structuredClone(D.fixture.states[control]);
        state.attributes.native_control.native_advice.room_night=step;
        state.last_updated=`2026-12-25T0${4+i}:00:00Z`;
        el.hass={...old,states:{...old.states,[control]:state}};
        const text=[...el.shadowRoot.querySelectorAll("[data-pc-night-tip]")].map(e=>e.textContent);
        el.hass=old;
        return text;
      }),{D,control:D.control});
      out["tips."+lang]=await p.evaluate(()=>{
        const row=window.el.shadowRoot.querySelector('[data-pc-feature="room_temp_climate_start_stop"]');
        row.querySelectorAll("details").forEach(d=>d.open=true);
        return [...row.querySelectorAll("[data-pc-night-tip]")].map(e=>e.innerText);
      });
      if(lang==="nl") await p.locator('[data-pc-feature="room_temp_climate_start_stop"]').screenshot({path:D.out+"/1642-planner.png"});
    }
    // The settings form of the same function.
    const open=async(lang,values)=>{
      await p.evaluate(({D,lang,values})=>{
        document.body.replaceChildren();
        window.calls=[];
        const el=document.body.appendChild(document.createElement("daikin-planner-card"));
        el.setConfig({default_tab:"control",language:lang});
        el.hass={...D.fixture,language:lang,connected:true,user:{id:"a",is_admin:true},callWS:async m=>{
          if(m.action==="save_profile"){window.calls.push(m.values);values=m.values;}
          return {revision:4,profiles:{room_temp_climate_start_stop:{fields:D.fields,values,source:"native",scope:"s",
            eligibility:"verified_settings",mode:"advise",effective:"advise"}},review:{}};
        }};
      },{D,lang,values});
      await p.locator('[data-pc-profile="room_temp_climate_start_stop"]').click();
      const form=p.locator("dcm-native-preferences [data-profile-form]");
      await form.waitFor();
      return form;
    };
    const parts=f=>["night_hours","night_from","night_until"].map(k=>f.locator(`[data-night="${k}"]`));
    out.labels={};
    for (const lang of D.langs) {
      const f=await open(lang,D.values), [on,from,until]=parts(f), target=f.locator('[data-preference="night_setpoint"]');
      assert(!await on.isChecked() && !await from.isVisible() && !await target.isVisible());
      await on.check();
      assert.deepEqual([await from.inputValue(),await until.inputValue(),await target.inputValue()],["22:00","06:00","20"]);
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
      out.labels[lang]=await f.evaluate(el=>[...el.querySelectorAll("[data-night],[data-preference=night_setpoint]")].map(e=>e.parentElement.innerText.trim()));
      if(["nl","de"].includes(lang)) await f.screenshot({path:D.out+"/1642-form-"+lang+".png"});
    }
    const f=await open("nl",D.values), [on,from,until]=parts(f), target=f.locator('[data-preference="night_setpoint"]');
    const save=f.locator('[data-act="save"]');
    const sent=async n=>{await p.waitForFunction(n=>window.calls.length===n,n);return p.evaluate(()=>window.calls.at(-1));};
    await on.check(); await from.fill("22:30"); await until.fill("22:30"); await until.blur();
    await save.click();
    assert.equal(await p.evaluate(()=>window.calls.length),0);          // equal times are no night
    await until.fill("24:10"); await save.click();
    assert.equal(await until.inputValue(), "24:10");
    assert.equal(await until.evaluate(e=>e.validationMessage), "Voer een geldige tijd in van 00:00 tot 23:59.");
    assert.equal(await p.evaluate(()=>window.calls.length),0);
    await until.fill("630"); await target.fill("20.5");
    const ready=f.locator('[data-preference="night_ready"]');
    assert(!await ready.isChecked()); await ready.check();
    assert.equal(await until.inputValue(),"06:30");
    await save.click();
    out.saved=await sent(1);
    assert(await parts(f)[0].isChecked());
    assert.equal(await parts(f)[1].inputValue(),"22:30");
    await parts(f)[0].uncheck();
    assert(!await f.locator('[data-preference="night_ready"]').isVisible());
    await f.locator('[data-act="save"]').click();
    out.off=await sent(2);
    process.stdout.write(JSON.stringify(out));
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exit(1)});
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_settings_and_planner_row_in_every_language(hass):
    s = home(hass)
    source = profiles.Source(s.entry.entry_id, s.cycle.entity_id, "scope", None)
    row = profiles.present({ROOM: source}, dict(profiles={}, revision=1))[0]["profiles"][ROOM]
    fixture = blocked_case("missing_or_ambiguous_feedback")
    fixture["states"][SENSOR]["last_updated"] = dt_util.utcnow().isoformat()
    fixture["states"][CONTROL]["attributes"].update(blueprints={}, blueprint_catalog={}, native_control=dict(
        mode="off", phase="shadow", planner_api=1, requested_modes={ROOM: "act"}, function_modes={ROOM: "act"},
        functions={ROOM: "idle"}, function_backends={ROOM: "onecta"}, native_advice={"decisions": {ROOM: "no_opportunity"}}))
    step = {"night_c": 20.5, "from": "22:00", "until": "06:00"}
    tip = {"day_c": 21.5, "warm_min": 75, "ready": "07:15", "saved_kwh": 0.3}
    shots = card.SHOTS / "v2"
    shots.mkdir(parents=True, exist_ok=True)
    data = json.dumps({"fixture": fixture, "files": [str(card.FRONT / n) for n in [*card.FILES, "dcm-native-words.js", "dcm-native-commission.js"]],
                       "langs": card.LANGS, "control": CONTROL, "out": str(shots), "fields": row["fields"], "values": row["values"],
                       "steps": [None, {"phase": "day", **step, "advice": {**tip, "warm_min": 0, "ready": None, "saved_kwh": None}},
                                 {"phase": "night", **step, "advice": None}, {"phase": "cold", **step, "advice": None},
                                 {"phase": "waiting", **step, "advice": tip}],
                       "ready": [{"phase": "night", **step, "until": "04:45", "ready": "06:00", "lead_min": 75, "advice": tip, "last": {"goal": "06:00", "warm": "06:12"}},
                                 {"phase": "night", **step, "ready": "06:00", "lead_min": None, "advice": None, "last": {"goal": "06:00", "warm": None}},
                                 {"phase": "night", **step, "ready": "06:00", "lead_min": 0, "advice": {**tip, "saved_kwh": None}},
                                 {"phase": "cold", **step, "ready": "06:00", "lead_min": 0, "advice": None}]}, default=str)
    result = await hass.async_add_executor_job(lambda: subprocess.run(
        ["node", "-e", BROWSER], text=True, capture_output=True, timeout=110, check=False, input=data))
    assert result.returncode == 0, result.stderr[-1800:]
    out = json.loads(result.stdout)
    for lang in card.LANGS:
        none, day, after, cold, waiting = out[lang]
        degrees = "20.5 °C" if lang == "en" else "20,5 °C"
        assert none == "" and degrees in day and "22:00" in day and degrees in after and "06:00" in after and degrees in waiting and degrees in cold
        assert len(set(out["labels"][lang])) == 4
        warm, saving = out["tips." + lang]
        assert all(part in warm for part in ("06:00", "75 min", degrees.replace("20", "21"), "07:15"))
        assert ("0.3 kWh" if lang == "en" else "0,3 kWh") in saving
        assert "{" not in warm + saving
        early, learning, warm_enough, frost = out["ready." + lang]
        assert len(early) == 3 and "06:12" in early[1] and "04:45" in early[0] and "06:00" in early[0] and warm not in early and "{" not in early[0]
        assert len(learning) == 2 and "06:00" in learning[1] and "{" not in early[1] + learning[1] and "06:00" in learning[0] and learning[0] != early[0]
        assert warm_enough == frost == []                                   # no advice to choose an earlier time yourself
        assert len(out["stay." + lang]) == 1 and "06:00" in out["stay." + lang][0]
    assert len({text for lang in card.LANGS for text in out[lang]}) == 4 * len(card.LANGS) + 1
    assert len({text for texts in out["labels"].values() for text in texts}) == 4 * len(card.LANGS)
    assert (out["saved"]["night_hours"], out["saved"]["night_setpoint"]) == ("22:30-06:30", 20.5)
    assert out["saved"]["night_ready"] is True
    assert out["off"] == {**out["saved"], "night_hours": "off"}
    assert room(s, **{k: v for k, v in out["saved"].items() if k != "backend_order"})        # DCM accepts what the form sends


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_through_the_integration(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    """Saved in the form, shown in the control sensor and in the signal for other systems."""
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    entry, runtime, *_ = await pilot(hass, tmp_path, monkeypatch, freezer, "onecta", "act", standalone=True)
    user = hass_admin_user.id
    local = dt_util.now()
    clock = [(local + timedelta(hours=h)).strftime("%H:%M") for h in (-1, 2)]
    try:
        assert entry.runtime_data.room_night is None
        change = edit(await call(hass, entry, "read_profiles", user=user), ROOM)
        change["values"] = {**change["values"], "night_hours": "-".join(clock), "night_setpoint": 19.5}
        await call(hass, entry, "save_profile", user=user, **dict(change, mode="advise"))
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        wanted = {"phase": "waiting", "night_c": 19.5, "from": clock[0], "until": clock[1], "acts": False, "advice": None}
        assert runtime.status["room_night_disabled"] is False
        assert runtime.status["native_advice"]["room_night"] == wanted == entry.runtime_data.room_night
        stored = (await call(hass, entry, "read_profiles", user=user))["profiles"][ROOM]["values"]
        assert (stored["night_hours"], stored["night_setpoint"]) == ("-".join(clock), 19.5)
        runtime.tracker.note(night.KEY, "2026-12-24")
        assert runtime.tracker.state[night.KEY] == "2026-12-24"
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.usefixtures("brussels")
@pytest.mark.parametrize("transition", ["uninterrupted", "restart", "missing"])
def test_cold_night_latch_survives_recovery_band(monkeypatch, transition):
    gate = {**ROOM_VALUES, "only_above_turnover": True, "turnover_fallback": 6}
    house = Home(monkeypatch, gate)
    sensor = binary_sensor.DaikinCycleMLBinarySensor.__new__(binary_sensor.DaikinCycleMLBinarySensor)
    sensor._key = "night_target"
    def at(clock, outdoor, reading):
        house.outdoor, house.reading = outdoor, (reading,)
        phase = house.at(f"2026-12-25T{clock}:00", monkeypatch)
        sensor.coordinator = house.coordinator
        return phase, night.lowers(house.coordinator), sensor.is_on
    assert at("00:00", 8, "off") == ("night", 20.5, True)
    assert at("02:00", 5.5, "heat") == ("cold", None, False)
    if transition == "restart":
        house.restart()
        house.coordinator = NS(data=None, room_night=None)
    elif transition == "missing":
        at("02:05", None, "heat")
    assert at("02:10", 5.9, "off") == ("cold", None, False)
    assert at("03:00", 6.1, "heat") == ("cold", None, False) == at("03:30", 6.1, "off")        # #1977: until the morning


@pytest.mark.usefixtures("brussels")
def test_cold_night_target_and_scope(monkeypatch):
    gate = {**ROOM_VALUES, "only_above_turnover": True, "turnover_fallback": 6}
    house = Home(monkeypatch, gate)
    house.outdoor = 5.5
    assert house.at("2026-12-25T02:00:00", monkeypatch) == "cold"
    stamp = datetime(2026, 12, 25, 2, 10, tzinfo=BRUSSELS).timestamp()
    latched = night.cold_latched(house, gate, 5.9, stamp)
    frame = replace(FRAME, target_c=21.5, minute=130, outdoor_c=5.9, night_cold=latched)
    assert latched and room_target(frame, gate) == 21.5
    assert room_target(replace(frame, night_cold=False), gate) == 20.5
    assert not night.cold_latched(house, {**gate, "night_setpoint": 19}, 5.9, stamp)
    assert not night.cold_latched(house, {**gate, "only_above_turnover": False}, 5.9, stamp)
    assert not night.cold_latched(house, gate, 6.1, stamp)
    assert not night.cold_latched(house, gate, 5.9, stamp + 86400)
    house.outdoor = 5.9
    assert house.at("2026-12-25T06:00:00", monkeypatch) == "day"
    assert not house.state[night.COLD_KEY]


@pytest.mark.usefixtures("brussels")
async def test_live_route_frame_uses_persisted_night_target(hass, monkeypatch):
    from custom_components.daikin_cycle_ml.native_routes import frame_for

    installation = home(hass)
    gate = {**ROOM_VALUES, "only_above_turnover": True, "turnover_fallback": 6}
    item = room(installation, **gate)
    house = Home(monkeypatch, dict(item.inputs))
    house.outdoor = 5.5
    assert house.at("2026-12-25T02:00:00", monkeypatch) == "cold"
    house.restart()
    stamp = datetime(2026, 12, 25, 2, 10, tzinfo=BRUSSELS).timestamp()
    auto = {"room_setpoint_c": 21.5, "room_setpoint_source": "entity", "outdoor_c": 5.9,
            "room_c": 20.7, "running": False, "defrost": False, "curve_learning": False,
            "run_min": 60, "safe_to_adjust": True}
    tracker = NS(coordinator=NS(data=NS(last_sample_ts=stamp, state="running", last_record=None)), state=house.state)
    cycle = NS(attributes={"automation": auto}, last_updated=NS(timestamp=lambda: stamp))
    frame = frame_for(tracker, cycle, item, stamp)
    assert frame.night_cold and room_target(frame, dict(item.inputs)) == 21.5
    assert room_advice(frame, (item,), stamp) == "consider_start"
    warm = frame_for(tracker, NS(attributes={"automation": {**auto, "outdoor_c": 6.1}}, last_updated=cycle.last_updated), item, stamp)
    assert not warm.night_cold and room_target(warm, dict(item.inputs)) == 20.5
