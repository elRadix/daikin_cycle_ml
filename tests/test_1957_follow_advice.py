"""#1957: with Automatic, DCM sets the learned temperature of each hot-water run shortly before it starts."""
from __future__ import annotations

import copy
import datetime as dt
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import dhw_follow as df
from custom_components.daikin_cycle_ml.dhw_target_set import TargetChange, tank_target
from custom_components.daikin_cycle_ml.engine import dhw_advice as advice
from custom_components.daikin_cycle_ml.engine.dhw_tank import HEATING, HEATER, OBSERVED
from tests.test_1614_tank_target import heat_pump  # noqa: F401

NUMBER = "number.tank"
READING = "sensor.follow_dhw_setpoint"
DAY = 86400.0
RUN = dt.datetime(2026, 1, 12, 12, tzinfo=dt.UTC).timestamp()       # a Monday
WEEK = [{"reheat_ts": RUN + i * DAY, "target_c": c} for i, c in enumerate([45.0, 53, None, 57])]


class Tank:
    def __init__(self, hass: Any) -> None:
        self.hass, self.store = hass, dict[str, Any]()
        self.found: dict[str, Any] | None = dict(route="espaltherma", entity=NUMBER, by="set", reason=None, saved=False,
                                                 target_c=51.0, min=45.0, max=60.0, step=1.0)
        self.coordinator = NS(db=NS(async_get_model_state=AsyncMock(side_effect=self.store.get),
                                    async_set_model_state=AsyncMock(side_effect=self.store.__setitem__)),
                              dhw_schedule={"legionella": {"status": "ok", "last_hot_ts": RUN - DAY, "scheduled": {"enabled": 1, "interval": 3, "start_hour": 3, "duration_min": 40}}}, dhw_usage={"hp_max_proven_tank_c": 60.0})
        self.target_change = TargetChange(hass)
        self.publish_target = MagicMock()
        self.water_off = lambda now: None
        self._pair = None
        self._clock = None
        self._echo = False
        self.cache = []
        self.next(RUN)
        self.hold(51)
        self.follow = df.Follow(self)
        self.follow.learn(WEEK, RUN - DAY)

    def next(self, start: float | None, heating: Any = False) -> None:
        self.coordinator.dhw_usage = {"hp_max_proven_tank_c": 60.0, "comfort_plan": {"heating": heating, **({"scheduled_reheat": {"start_ts": start}} if start else {})}}

    def bind_v2(self, pump: Any, freezer: Any, *, echo: bool = False) -> None:
        """A real HA registry pair, although the heat pump itself is simulated."""
        self._pair, self._clock, self._echo = pump, freezer, echo
        self.schedule_current = lambda: True
        self.coordinator.dhw_schedule.update(source="schedule", ts=RUN - 3600, current={
            "id": "1", "mode": "tank", "enabled": True,
            "days": {day: [{"time": "10:00", "action": "comfort"}, {"time": "12:00", "action": "comfort"},
                           {"time": "15:00", "action": "turn_off"}]
                     for day in ("monday", "tuesday", "wednesday", "thursday")}})
        # The minimal constructor initially has only an unregistered simulated
        # state. Release that name before installing the actual registry pair.
        self.hass.states.async_remove(NUMBER)
        assert pump.add("number", "tank", "51") == NUMBER
        assert pump.add("sensor", "follow_dhw_setpoint", "51", unit_of_measurement="°C") == READING
        self.hold(51.0)
        self.readback(51.0)

    def readback(self, value: Any, **attrs: Any) -> None:
        self.hass.states.async_set(READING, str(value), {"unit_of_measurement": "°C", **attrs})

    def hold(self, value: Any, **attrs: Any) -> None:
        if self._pair is not None:
            curve = (self.found or {}).get("by") == "curve"
            attrs = {"ram_only": True, "restoring": False, "held": -1 if curve else float(value),
                     "effective": float(value), "ceiling": 65., "curve_low": 60.,
                     "curve_orig_hi": -1 if curve else 58., "curve_orig_lo": -1 if curve else 60., **attrs}
        self.hass.states.async_set(NUMBER, str(value), attrs)
        if self._echo:
            self.readback(value)

    def live(self, now: float, *, publish: bool = False) -> None:
        """Report live activity at the actual synthetic clock; no freshness bypass."""
        if self._clock is not None:
            self._clock.move_to(dt.datetime.fromtimestamp(now, dt.UTC))
        self.hass.states.async_set(self.tank_entity(), "50", getattr(self, "tank_attrs", {}))
        plan = self.coordinator.dhw_usage["comfort_plan"]
        self.coordinator.dhw_schedule["ts"] = now
        plan.update(as_of=now, tank_sample_ts=now)
        flags = HEATING if plan.get("heating") is True else 0
        if self.cache and self.cache[-1][2] & HEATER:
            flags |= HEATER
        self.cache[:] = [(now, 50., OBSERVED | flags)]
        if publish and self._pair is not None:
            state = self.hass.states.get(NUMBER)
            if state is not None:
                self.hold(float(state.state))

    async def tick(self, follow: Any, now: float) -> None:
        self.live(now, publish=True)
        await follow.async_tick(now)

    def target(self) -> Any:
        return self.found

    def tank_entity(self) -> str:
        return "sensor.espaltherma_dhw_tank_temp_r5t"


@pytest.fixture
async def tank(hass: Any, monkeypatch: pytest.MonkeyPatch, freezer: Any, heat_pump: Any) -> Tank:  # noqa: F811
    from tests.test_1614_tank_target import simulated_installer_fields
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_target.hygiene_fields", simulated_installer_fields)
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to(dt.datetime.fromtimestamp(RUN - 600, dt.UTC))
    result = Tank(hass)
    result.bind_v2(heat_pump, freezer, echo=True)
    return result


async def test_each_run_gets_its_own_temperature_once(tank: Tank) -> None:
    calls = async_mock_service(tank.hass, "number", "set_value")
    f = tank.follow
    await tank.tick(f, RUN - 1800)
    assert f.public(tank.found, RUN - DAY)["solar_status"] == "manual"
    assert not calls and f.public(tank.found, RUN - DAY)["next"] == {"ts": RUN, "c": 45.0, "learned": True, "sun_k": 0.0}      # off: only shown
    assert await f.turn(True, tank.found)
    await tank.tick(f, RUN - 3700)
    assert not calls                                                    # not hours before: a higher target can start a run at once
    tank.next(RUN, heating=None)
    await tank.tick(f, RUN - 3000)
    assert not calls                                                    # unknown whether hot water runs now
    tank.next(RUN)
    await tank.tick(f, RUN - 2900)
    await tank.tick(f, RUN - 2800)
    assert [c.data for c in calls] == [{"value": 45.0, "entity_id": NUMBER}]
    tank.hold(45)
    await tank.tick(f, RUN - 2700)
    assert f.state["override"]["goal"] == 45.0 and f.state["override"]["phase"] == "held"
    # The temporary target lives for the observed run, not the next day.
    tank.next(RUN + DAY, heating=True)
    await tank.tick(f, RUN + 60)
    tank.next(RUN + DAY, heating=False)
    await tank.tick(f, RUN + 180)
    assert [c.data["value"] for c in calls] == [45., 51.]
    tank.hold(51)
    await tank.tick(f, RUN + 240)
    assert f.state["override"] is None
    # After restart the switch and the learned target still apply to the next run.
    f.close()
    f = tank.follow = df.Follow(tank)
    await f.async_load()
    f.learn(WEEK, RUN + 3600)
    tank.next(RUN + DAY)
    await tank.tick(f, RUN + DAY - 600)
    assert calls[-1].data["value"] == 53.0
    tank.hold(53)
    tank.next(RUN + 2 * DAY, heating=True)
    await tank.tick(f, RUN + DAY + 60)
    tank.next(RUN + 2 * DAY, heating=False)
    await tank.tick(f, RUN + DAY + 180)
    assert [c.data["value"] for c in calls] == [45., 51., 53., 51.]
    tank.hold(51)
    await tank.tick(f, RUN + DAY + 240)
    # No learned temperature on this run: the original human target is already present.
    assert f.public(tank.found, RUN + DAY)["next"] == {"ts": RUN + 2 * DAY, "c": 51.0, "learned": False, "sun_k": 0.0}
    await tank.tick(f, RUN + 2 * DAY - 600)
    assert len(calls) == 4
    tank.next(None)
    await tank.tick(f, RUN + 2 * DAY)
    assert f.public(tank.found, RUN)["next"] is None and len(calls) == 4


async def test_a_run_moved_to_the_sun_keeps_the_temperature_of_its_day(tank: Tank) -> None:
    calls = async_mock_service(tank.hass, "number", "set_value")
    f = tank.follow
    await f.turn(True, tank.found)
    f.learn(WEEK, RUN - 4 * 3600)
    f.learn([{"reheat_ts": RUN - 7200, "target_c": None}, *WEEK[1:]], RUN - 3 * 3600)      # moved: too long until the next run
    tank.next(RUN - 7200)
    await tank.tick(f, RUN - 7800)
    assert calls[0].data["value"] == 45.0
    f.learn([], RUN - 3 * 3600 + df.KEEP_S)
    assert [r["c"] for r in f.runs()] == [53, 57]                       # an old one is not kept forever


async def test_an_equal_temperature_is_not_sent(tank: Tank) -> None:
    calls = async_mock_service(tank.hass, "number", "set_value")
    tank.hold(45)
    await tank.follow.turn(True, tank.found)
    await tank.tick(tank.follow, RUN - 600)
    assert not calls and tank.follow.state["run"] == RUN


async def test_the_user_and_the_unit_come_first(tank: Tank) -> None:
    calls = async_mock_service(tank.hass, "number", "set_value")
    f = tank.follow
    await f.turn(True, tank.found)
    tank.hold(56)                                                       # set elsewhere
    await tank.tick(f, RUN - 1800)
    tank.hold(51)
    await tank.tick(f, RUN - 1700)                                      # only a control that restarted
    assert f.state["on"] and len(calls) == 1
    tank.hold(56)
    await tank.tick(f, RUN + 60)
    await tank.tick(f, RUN + 60 + df.CHANGED_S)
    assert f.state["on"] is False and f.public(tank.found, RUN)["ended"] == "changed"
    assert f.state["mine"] == 56.0                                      # and DCM keeps what the user set
    assert await f.turn(False, None) and f.state["ended"] is None and f.state["mine"] is None
    await f.turn(True, tank.found)
    assert tank.found is not None
    tank.found["by"] = "curve"                                          # the unit went back to its curve: set it again
    tank.next(RUN + DAY)
    await tank.tick(f, RUN + DAY - 600)
    assert calls[-1].data["value"] == 53.0
    for wrong in (None, {**tank.found, "reason": "smart"}, {**tank.found, "saved": True}):
        tank.found = wrong
        assert not await f.turn(True, wrong)
        await tank.tick(f, RUN + DAY - 500)
    assert len(calls) == 2
    assert [df.Follow.blocked(x) for x in (None, {"entity": "a", "reason": "smart"}, {"entity": "a", "reason": None, "route": "espaltherma"})] == [
        "no_control", "smart", "memory"]


async def test_a_temperature_that_the_user_chose_stays(tank: Tank, monkeypatch: pytest.MonkeyPatch) -> None:
    calls, f = async_mock_service(tank.hass, "number", "set_value"), tank.follow
    monkeypatch.setattr(df.time, "time", lambda: RUN)
    assert tank.found is not None
    await f.async_tick(RUN)                                             # nothing chosen: nothing to keep
    await f.choose(54.0)
    tank.found["by"] = "curve"
    await f.async_tick(RUN + 60)
    assert not calls                                                    # the unit still has to answer the user's own command
    await f.async_tick(RUN + 600)
    await f.async_tick(RUN + 660)
    assert [c.data["value"] for c in calls] == [54.0]                   # it went back to its curve: once more
    tank.found["by"] = "set"
    tank.hold(54)
    await f.async_tick(RUN + 5000)
    tank.hold(48)                                                       # the newest choice counts, also from another app
    await f.async_tick(RUN + 6000)
    await f.async_tick(RUN + 6600)
    assert f.state["mine"] == 48.0 and f.state["ended"] is None and len(calls) == 1
    await f.turn(True, tank.found)
    assert f.state["mine"] is None
    await f.turn(False, tank.found)
    assert f.state["mine"] == 48.0
    tank.found["by"] = "curve"
    await f.choose(None)                                                # the user wants the curve
    await f.async_tick(RUN + 9000)
    assert len(calls) == 1


async def test_spare_sun_heats_the_tank_further(tank: Tank) -> None:
    calls, f, c = async_mock_service(tank.hass, "number", "set_value"), tank.follow, tank.coordinator
    now = RUN - 600
    c.dhw_usage |= {"litres": 230, "hp_max_tank_c": 55.4, "hp_max_proven_tank_c": 55.4}
    c.control = NS(native=NS(status={"requested_modes": {"solar_boost": "advise"}, "function_modes": {"solar_boost": "advise"}}))
    rows = [{"ts": RUN - 3600, "spare": 5.0}, {"ts": RUN, "spare": 0.4}, {"ts": RUN + 3600, "spare": 0.7}, {"ts": RUN + 7200, "spare": 5.0}]
    c.solar_plan = {"ts": now - 60, "plan": {"base_src": "learned", "rows": rows}}
    await f.turn(True, tank.found)

    def goal() -> tuple[float, float]:
        after = f.public(tank.found, now)["next"]
        return after["c"], after["sun_k"]

    assert goal() == (45.0, 0.0)                                        # Solar boost only advises
    c.control.native.status["requested_modes"]["solar_boost"] = "act"
    c.control.native.status["function_modes"]["solar_boost"] = "act"
    assert f.public(tank.found, now)["solar_status"] == "ready"
    assert goal() == (53.0, 8.0)                                        # 1.1 kWh of sun is 2.2 kWh of heat: 8 K in 230 litres
    rows[1]["spare"] = 3.0
    assert goal() == (55.0, 10.0)                                       # not above what the heat pump reaches by itself
    rows[1]["spare"] = rows[2]["spare"] = 0.0
    assert goal() == (45.0, 0.0)
    rows[1]["spare"] = 3.0
    for stale in ({"ts": now - 86400}, {"plan": {"base_src": "default", "rows": rows}}):
        good, c.solar_plan = c.solar_plan, {**c.solar_plan, **stale}
        assert goal() == (45.0, 0.0)
        c.solar_plan = good
    c.dhw_usage["hp_max_tank_c"] = c.dhw_usage["hp_max_proven_tank_c"] = None
    assert goal() == (45.0, 0.0)
    c.dhw_usage["hp_max_tank_c"] = c.dhw_usage["hp_max_proven_tank_c"] = 55.4
    await tank.tick(f, now)
    assert [x.data["value"] for x in calls] == [55.0]


async def test_the_real_limit_is_found_step_by_step(tank: Tank) -> None:
    """#1959: one degree above the measured limit on spare sun, until the electric heater comes on."""
    calls, f, c, cache = async_mock_service(tank.hass, "number", "set_value"), tank.follow, tank.coordinator, []
    tank.cache = cache
    c.control = NS(native=NS(status={"requested_modes": {"solar_boost": "act"}, "function_modes": {"solar_boost": "act"}}))

    async def run(start: float, reach: float, heater: bool, attrs: dict[str, Any]) -> float:
        c.dhw_schedule["legionella"]["last_hot_ts"] = start - DAY
        tank.next(start)
        c.dhw_usage |= {"litres": 230, "hp_max_tank_c": reach, "hp_max_proven_tank_c": reach}
        c.data = NS(attrs=attrs)
        c.solar_plan = {"ts": start - 700, "plan": {"base_src": "learned", "rows": [{"ts": start, "spare": 5.0}]}}
        cache[:] = [(start - 660, 45.0, OBSERVED)]
        await tank.tick(f, start - 600)
        goal = calls[-1].data["value"]
        tank.hold(goal)
        tank.next(start + DAY, heating=True)
        cache[:] = [(start + 60, 50.0, OBSERVED | HEATING | (HEATER if heater else 0))]
        await tank.tick(f, start + 60)
        chosen = calls[-1].data["value"]
        if heater:
            assert [x.data["value"] for x in calls[-2:]] == [goal, chosen]
            tank.hold(chosen)
            cache[:] = [(start + 120, 50., OBSERVED | HEATING)]
            await tank.tick(f, start + 120)
        tank.next(start + DAY, heating=False)
        cache[:] = [(start + 240, 50., OBSERVED)]
        await tank.tick(f, start + 240)
        assert calls[-1].data["value"] == 45.0
        tank.hold(45)
        await tank.tick(f, start + 300)
        assert f.state["override"] is None
        return chosen

    assert tank.found is not None
    tank.found["target_c"], f.days = 45.0, {}                           # no learned temperatures: only the sun counts
    tank.hold(45)
    await f.turn(True, tank.found)
    for attrs in ({}, {"BUH Step1": "unavailable"}):
        await f._save(run=None)
        assert await run(RUN, 48.0, False, attrs) == 48.0               # the heater cannot be seen: no try
    assert await run(RUN + DAY, 48.0, False, {"BUH Step1": "OFF"}) == 49.0
    assert await run(RUN + 2 * DAY, 49.0, True, {"BSH": 0}) == 49.0     # tried 50, the heater came on: back at once
    assert [x.data["value"] for x in calls[-3:]] == [50.0, 49.0, 45.0] and f.state["safe"] is None
    tank.follow = f = df.Follow(tank)                                   # a restart does not forget it
    await f.async_load()
    tank.hold(45)
    await f._save(last=45.0)
    assert await run(RUN + 9 * DAY, 49.0, False, {"BSH": 0}) == 49.0
    tank.hold(45)
    await f._save(last=45.0)
    assert await run(RUN + 17 * DAY, 49.0, False, {"BSH": 0}) == 50.0


def test_the_heater_inside_the_tank_is_no_heat_pump() -> None:
    from custom_components.daikin_cycle_ml.dhw_usage import sample_of
    from custom_components.daikin_cycle_ml.engine import dhw_tank as dt_
    snap = NS(state="running", mode="dhw", attrs={"DHW tank temp. (R5T)": 55.0, "BSH": "ON"})
    got = sample_of(snap)
    assert got is not None and got[1] & dt_.HEATER
    snap.attrs["BSH"] = "OFF"
    got = sample_of(snap)
    assert got is not None and not got[1] & dt_.HEATER


async def test_disinfection(tank: Tank) -> None:
    calls = async_mock_service(tank.hass, "number", "set_value")
    await tank.follow.turn(True, tank.found)
    tank.hold(45)
    tank.follow.state["last"] = 45.0
    tank.coordinator.dhw_schedule |= {"legionella": {"status": "ok", "last_hot_ts": RUN - DAY, "scheduled": {"enabled": 1, "start_hour": 12, "duration_min": 60}}}
    await tank.tick(tank.follow, RUN - 600)
    assert not calls                                                    # a disinfection is near: nothing changes
    tank.coordinator.dhw_schedule |= {"legionella": {"status": "overdue", "scheduled": {
        "enabled": 1, "interval": 3, "start_hour": 3, "duration_min": 40}}}
    await tank.tick(tank.follow, RUN - 500)
    assert calls[0].data["value"] == 51.0                               # too long without: back to the user's own setting


async def test_other_controls_and_errors(tank: Tank, caplog: pytest.LogCaptureFixture) -> None:
    heater = "water_heater.tank"
    tank.found = dict(route="onecta", entity=heater, by="set", reason=None, target_c=None, min=30.0, max=60.0, step=0.5)
    assert not await tank.follow.turn(True, tank.found)                 # the control says nothing yet
    tank.hass.states.async_set(heater, "on", {"temperature": 51})
    calls = async_mock_service(tank.hass, "water_heater", "set_temperature", raise_exception=HomeAssistantError("no"))
    assert await tank.follow.turn(True, tank.found)
    await tank.follow.async_tick(RUN - 600)
    assert calls[0].data == {"temperature": 45.0, "entity_id": heater} and "reported an error" in caplog.text
    await tank.follow.async_tick(RUN - 500)
    assert tank.follow.state["on"] and len(calls) == 1
    tank.found["target_c"] = None
    await tank.follow.turn(False, tank.found)
    assert tank.follow.public(tank.found, RUN - 600)["next"] is None


async def test_the_switch_in_the_planner(tank: Tank) -> None:
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    entry = MockConfigEntry(domain="daikin_cycle_ml")
    entry.add_to_hass(tank.hass)
    entry.runtime_data = NS(dhw_tank=tank)
    connection = MagicMock()

    async def send(on: bool, entry_id: str = entry.entry_id) -> Any:
        connection.reset_mock()
        await df.tank_follow.__wrapped__(tank.hass, connection, {"id": 1, "type": df.COMMAND, "entry_id": entry_id, "on": on})
        return connection.send_error.call_args.args[1] if connection.send_error.called else connection.send_result.call_args.args[1]

    connection.user.permissions.check_entity.return_value = False
    assert await send(True) == "unauthorized" and await send(True, "other") == "changed"
    connection.user.permissions.check_entity.return_value = True
    assert await send(True) == {"on": True} and tank.publish_target.call_count == 1 and tank.store[df.KEY]["base"] == 51.0
    async_mock_service(tank.hass, "number", "set_value")                # a temperature chosen in the Planner ends it
    await tank_target.__wrapped__(tank.hass, connection, {"id": 1, "type": "x", "entry_id": entry.entry_id, "route": "espaltherma",
                                                          "entity": NUMBER, "by": "set", "value": 52.0})
    assert tank.follow.state["on"] is False and tank.follow.state["ended"] is None and tank.follow.state["mine"] == 52.0
    assert tank.found is not None
    tank.found["saved"] = True
    assert await send(True) == "changed"


def test_the_fixed_advice_covers_every_run() -> None:
    runs = [{"ts": RUN, "c": 45.0}, {"ts": RUN + 5 * DAY, "c": 57.0}]
    old = {"needed_c": 49.0, "setpoint_c": 61.0, "reason": None, "worst": {"weekday": "sunday", "time": "10:30"}, "late_reheats": [],
           "advice": {"kind": "lower", "setpoint_c": 49.0, "from_c": 61.0, "kwh_week": 6.0, "loss_kwh_week": 3.0, "eur_month": None}}
    zone = dt_util.UTC
    new = advice.for_every_run(old, runs, zone, "en")
    assert new is not None and new["needed_c"] == 57.0 and new["worst"]["weekday"] == "saturday" and new["diff_k"] == 4.0
    assert new["advice"] == {"kind": "lower", "setpoint_c": 57.0, "from_c": 61.0, "kwh_week": 2.0, "loss_kwh_week": 1.0, "eur_month": None}
    assert "57" in new["text"] and "49" not in new["text"]
    small = advice.for_every_run({**old, "setpoint_c": None, "advice": {**old["advice"], "from_c": 58.0}}, runs, zone, "en")
    assert small is not None and small["advice"] is None and small["reason"] == "setpoint_ok"
    more = advice.for_every_run({**old, "setpoint_c": 45.0, "advice": {"kind": "raise", "setpoint_c": 49.0, "from_c": 45.0}}, runs, zone, "en")
    assert more is not None and more["advice"]["setpoint_c"] == 57.0
    fits = advice.for_every_run({**old, "advice": None}, runs, zone, "en")
    assert fits is not None and fits["advice"] is None and fits["needed_c"] == 57.0
    for same in (None, {**old, "needed_c": 60.0}, {**old, "reason": "insufficient_capacity"}):
        assert advice.for_every_run(same, runs, zone, "en") is same
    following = advice.for_every_run(old, runs, zone, "en", True)
    assert following is not None and following["advice"] is None and following["text"] is None


def test_the_next_run_in_the_card_shows_the_temperature_that_dcm_sets(monkeypatch: pytest.MonkeyPatch) -> None:
    from custom_components.daikin_cycle_ml import dhw_usage as du
    monkeypatch.setattr(du, "known_tank_litres", lambda c: None)
    for on, shown in ((True, 45.0), (False, 51.0)):
        usage = MagicMock()
        usage.follow.state = {"on": on}
        usage.follow.runs.return_value = []
        usage.target.return_value = {"follow": {"next": {"ts": RUN, "c": 45.0}}}
        usage.coordinator = NS(dhw_usage={"comfort_plan": {"scheduled_reheat": {"target_c": 51.0}}}, dhw_schedule={})
        du.DhwUsage._refresh_window(usage, RUN)
        assert usage.coordinator.dhw_usage["comfort_plan"]["scheduled_reheat"]["target_c"] == shown


@pytest.mark.parametrize("blocked", ["heating", "unknown_heating", "disinfection"])
async def test_manual_choice_reassertion_waits_for_safe_tank(tank: Tank, monkeypatch: pytest.MonkeyPatch, blocked: str) -> None:
    calls = async_mock_service(tank.hass, "number", "set_value")
    now = RUN - 600
    monkeypatch.setattr(df.time, "time", lambda: now - df.CHANGED_S)
    await tank.follow.choose(54.0)
    assert tank.found is not None
    tank.found["by"] = "curve"
    tank.next(RUN, heating=True if blocked == "heating" else None if blocked == "unknown_heating" else False)
    if blocked == "disinfection":
        tank.coordinator.dhw_schedule |= {"legionella": {"status": "ok", "last_hot_ts": RUN - DAY, "scheduled": {"enabled": 1, "start_hour": 12, "duration_min": 60}}}
        assert tank.follow._hygiene(now, RUN) == "wait"
    await tank.follow.async_tick(now)
    assert tank.follow.state["mine"] == 54.0
    assert not calls, f"background reassertion issued {calls[0].data} during {blocked}"
    tank.next(RUN, heating=False)
    tank.coordinator.dhw_schedule |= {"legionella": {"status": "ok", "last_hot_ts": RUN - DAY, "scheduled": {"enabled": 1, "interval": 3, "start_hour": 3, "duration_min": 40}}}
    await tank.follow.async_tick(now + 60)
    assert [c.data for c in calls] == [{"value": 54.0, "entity_id": NUMBER}]


async def test_manual_choice_reasserts_when_clear(tank: Tank, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = async_mock_service(tank.hass, "number", "set_value")
    now = RUN - 600
    monkeypatch.setattr(df.time, "time", lambda: now - df.CHANGED_S)
    await tank.follow.choose(54.0)
    assert tank.found is not None
    tank.found["by"] = "curve"
    tank.next(RUN, heating=False)
    await tank.follow.async_tick(now)
    assert [c.data for c in calls] == [{"value": 54.0, "entity_id": NUMBER}]


@pytest.mark.parametrize("effective, block", [
    ("advise", None), ("ask", None), ("off", None), (None, None),
    ("act", "paused"), ("act", "stopping"),
])
async def test_solar_uplift_requires_effective_automatic(tank: Tank, effective: str | None, block: str | None) -> None:
    calls = async_mock_service(tank.hass, "number", "set_value")
    now = RUN - 600
    c = tank.coordinator
    c.dhw_usage |= {"litres": 230, "hp_max_tank_c": 49.0, "hp_max_proven_tank_c": 49.0}
    c.data = NS(attrs={"BSH": 0})  # A visible heater can qualify the probe, not grant solar authority.
    c.control = NS(native=NS(status={"requested_modes": {"solar_boost": "act"},
                                     "function_modes": {} if effective is None else {"solar_boost": effective}}))
    if block == "paused":
        c.control.native.status["paused_functions"] = {"solar_boost": now + 3600}
    elif block == "stopping":
        c.control.native.status["stopping_functions"] = ["solar_boost"]
    c.solar_plan = {"ts": now - 60, "plan": {"base_src": "learned", "rows": [
        {"ts": RUN, "spare": 0.4}, {"ts": RUN + 3600, "spare": 0.7}]}}
    await tank.follow.turn(True, tank.found)
    assert tank.follow._probe_k(now) == df.PROBE_K
    view = tank.follow.public(tank.found, now)
    assert view["solar_status"] == ("paused" if block else "not_automatic")
    uplift = view["next"]["sun_k"]
    await tank.tick(tank.follow, now)
    assert (uplift, [x.data["value"] for x in calls]) == (0.0, [45.0])
    assert tank.follow.state["safe"] is None
    assert tank.follow.public(tank.found, now)["sun"] == {"runs": 0, "solar_kwh": 0.0}


async def test_solar_status_reports_blocked_tank_control(tank: Tank) -> None:
    await tank.follow.turn(True, tank.found)
    assert tank.follow.public(None, RUN)["solar_status"] == "blocked"

async def test_heater_probe_cannot_lower_target_inside_disinfection(tank: Tank):
    calls = async_mock_service(tank.hass, "number", "set_value")
    await tank.follow.turn(True, tank.found)
    await tank.follow._save(safe=48., asked=50., last=50.)
    tank.hold(50)
    now = RUN
    tank.cache = [(now - 60, 50., 3)]
    tank.coordinator.dhw_schedule |= {"legionella": {"status": "ok", "last_hot_ts": RUN - DAY,
        "scheduled": {"enabled": 1, "start_hour": 12, "duration_min": 60}}}
    await tank.follow.async_tick(now)
    assert not calls and tank.follow.state["safe"] == 48.
    # Unknown current installer timer also cannot lower the target.
    tank.coordinator.dhw_schedule["legionella"]["scheduled"] = None
    await tank.follow.async_tick(now + 60)
    assert not calls and tank.follow.state["safe"] == 48.


async def test_stale_heat_still_reserves_timer_and_send_rechecks_under_lock(tank: Tank):
    now = RUN - 600
    f = tank.follow
    calls = async_mock_service(tank.hass, "number", "set_value")
    assert tank.found is not None
    await f.turn(True, tank.found)
    tank.coordinator.dhw_schedule = {"legionella": {"last_hot_ts": None, "scheduled":
        {"enabled": 1, "start_hour": 12, "duration_min": 60}}}
    assert f._hygiene(now, RUN) == "wait"
    assert not await f._send(tank.found, 45., run=RUN, now=now)
    # A disabled timer is not evidence that the water was hot enough.
    tank.coordinator.dhw_schedule["legionella"]["scheduled"] = {"enabled": 0}
    assert f._hygiene(now, RUN) == "due"
    assert not await f._send(tank.found, 45., run=RUN, now=now)
    assert not calls
    assert await f._send(tank.found, 51., run=RUN, now=now)
    assert [c.data["value"] for c in calls] == [51.]


async def test_each_day_gets_its_learned_temperature_also_above_the_setting_of_the_user(tank):
    """#2035: a day that needs more than one tank holds gets the best that the heat pump reaches by itself."""
    await tank.follow.async_load()
    assert await tank.follow.turn(True, tank.found)
    tank.follow.days.clear()
    tank.follow.learn([{"reheat_ts": RUN, "target_c": None, "short": True, "best_c": 59.0}, {"reheat_ts": RUN + DAY, "target_c": 57},
                       {"reheat_ts": RUN + 2 * DAY, "target_c": 46}], RUN - DAY)
    said = tank.follow.public(tank.found, RUN - 600)
    assert [row["c"] for row in said["runs"]] == [59, 57, 46]
    assert said["next"] == {"ts": RUN, "c": 59, "learned": True, "sun_k": 0.0, "short": True}
    await tank.follow._save(base=60.0)                            # measured while the tank was set lower: no reason to go below the setting
    assert [row["c"] for row in tank.follow.runs()] == [60, 57, 46]
    tank.follow._override_status = "uncertain"
    assert tank.follow.public(tank.found, RUN - 600)["solar_status"] == "waiting"


async def test_a_run_without_a_learned_temperature_is_shown_with_the_own_setting(tank):
    """#2039: only shown. DCM still has no learned temperature for that run."""
    await tank.follow.async_load()
    tank.follow.days.clear()
    week = [{"reheat_ts": RUN, "target_c": 57}, {"reheat_ts": RUN + DAY, "target_c": None}]
    tank.follow.learn(week, RUN - DAY)
    own = {"ts": RUN + DAY, "c": 51, "own": True}
    for on in (False, True):
        assert not on or await tank.follow.turn(True, tank.found)
        assert tank.follow.public(tank.found, RUN - 600)["runs"] == [{"ts": RUN, "c": 57}, own]
    assert len(tank.follow.runs()) == 1
    assert own not in tank.follow.public(tank.found, RUN + DAY)["runs"]
    tank.follow.learn(week[1:], RUN - DAY)          # a day that was learned before keeps its temperature
    tank.follow.learn([{**week[0], "target_c": None}], RUN - DAY + 60)
    assert tank.follow.unlearned == []


@pytest.mark.parametrize("feedback", ["fresh", "stale", "mismatch"])
async def test_old_durable_pending_receipt_recovers_after_restart(
    tank: Tank, tmp_path: Any, freezer: Any, feedback: str,
) -> None:
    """A legitimate pre-upgrade pending journal does not contain the new there field."""
    from custom_components.daikin_cycle_ml.storage.db import CycleDB
    from tests.test_v2_restart_open_cycle_e2e import _mk_db

    db = await _mk_db(tmp_path)
    tank.coordinator.db = db
    calls = async_mock_service(tank.hass, "number", "set_value")
    f = tank.follow
    try:
        await f.async_load()
        assert await f.turn(True, tank.found)
        await tank.tick(f, RUN - 600)
        assert [c.data for c in calls] == [{"value": 45.0, "entity_id": NUMBER}]
        pending = copy.deepcopy(f.state["pending"])
        assert pending["sent"] is True and pending["receipt"]["there"] is False
        # The preceding released schema stored all these same fields except there.
        del pending["receipt"]["there"]
        assert await f._save(pending=pending)
        assert (await db.async_get_model_state(df.KEY))["pending"] == pending
    finally:
        f.close()
        tank.target_change.close()
        await db.async_close()
    reopened = CycleDB(str(tmp_path / "cycle.db"))
    await reopened.async_open()
    tank.coordinator.db = reopened
    tank.target_change = TargetChange(tank.hass)
    tank.follow = f = df.Follow(tank)
    try:
        await f.async_load()
        assert f.state["pending"] == pending and not f.state.get("override")
        now = RUN - 540
        freezer.move_to(dt.datetime.fromtimestamp(now, dt.UTC))
        tank._echo = False
        tank.live(now)
        tank.hold(45)
        if feedback == "fresh":
            tank.readback(45)
        elif feedback == "mismatch":
            tank.readback(51)
        else:
            freezer.move_to(dt.datetime.fromtimestamp(pending["receipt"]["at"], dt.UTC))
            tank.readback(45)
            freezer.move_to(dt.datetime.fromtimestamp(now, dt.UTC))
            assert tank.hass.states.get(READING).last_reported.timestamp() <= pending["receipt"]["at"]
        assert tank.hass.states.get(NUMBER).last_reported.timestamp() > pending["receipt"]["at"]
        await f._confirm_pending(tank.found, 45, now)
        saved = await reopened.async_get_model_state(df.KEY)
        if feedback == "fresh":
            assert saved["pending"] is None and saved["override"]["goal"] == 45
        else:
            assert saved["pending"] == pending and not saved.get("override")
        assert len(calls) == 1
    finally:
        f.close()
        tank.target_change.close()
        await reopened.async_close()
