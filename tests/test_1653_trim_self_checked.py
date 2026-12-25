"""Comfort Trim without a signing gateway: the heat pump itself confirms the water offset (#1653)."""
import json
import time
from dataclasses import replace

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import native_trim_self as own
from custom_components.daikin_cycle_ml.native_autonomy import Autonomous, Mandate
from custom_components.daikin_cycle_ml.native_observation import observe, source
from custom_components.daikin_cycle_ml.native_pairing import administer
from custom_components.daikin_cycle_ml.native_standalone import FEATURE
from tests import loop_clock
from tests.test_1086_live_provider import P12, blueprint, call, pilot, real_reload  # noqa: F401
from tests.test_1086_profiles import edit
from tests.test_native_standalone_act import review_bridge

HOMES = ["onecta_esp", "onecta_bus", "p1p2_only"]
pytestmark = [blueprint.HASS, pytest.mark.usefixtures("real_reload")]


class Home:
    """One heat pump whose water setpoint follows the offset it really got."""

    def __init__(self, hass, freezer, kind):
        self.hass, self.freezer, self.kind = hass, freezer, kind
        self.follows, self.curve = True, 31.0

    async def build(self, tmp_path, monkeypatch, user, mode):
        hass, kind = self.hass, self.kind
        self.user, registry, devices = user, er.async_get(hass), dr.async_get(hass)
        self.entry, self.runtime, sensor, publish, self.writes, _ = await pilot(
            hass, tmp_path, monkeypatch, self.freezer, P12 if kind == "p1p2_only" else "onecta", mode, standalone=True)
        self.offset = float(hass.states.get(sensor).state)
        self.cycle = next(row for row in hass.states.async_all("sensor") if "automation" in row.attributes)
        self.auto = dict(self.cycle.attributes["automation"])
        if kind == "p1p2_only":
            self.bridge = await review_bridge(hass, self.entry, self.runtime, sensor, user, monkeypatch, self.freezer)
            self.target = "climate.bridge0_lwt_deviation_heating"
            row = registry.async_get(sensor)
            mqtt = hass.config_entries.async_get_entry(row.config_entry_id)
            self.water = registry.async_get_or_create("sensor", "mqtt", "P1P2MQTT_fixture_S1_LWT_Setpoint_1",
                                                      config_entry=mqtt, device_id=row.device_id).entity_id
            # The bridge sends no raw messages here, as on every normal installation.
            from custom_components.daikin_cycle_ml import native_p1p2_receipts as receipts

            for receiver in hass.data[receipts.KEY].values():
                monkeypatch.setattr(receiver, "reading", lambda now: (_ for _ in ()).throw(
                    receipts.Blocked("p1p2_receipt_unavailable")))
            self.sensor = sensor
        else:
            self.target = next(r.entity_id for r in registry.entities.values()
                               if r.platform == "daikin_onecta" and r.domain == "number")
            unit = registry.async_get(self.target)
            mode_sensor = registry.async_get_or_create(
                "sensor", "daikin_onecta", "mode", device_id=unit.device_id, translation_key="setpointmode",
                config_entry=hass.config_entries.async_get_entry(unit.config_entry_id)).entity_id
            hass.states.async_set(mode_sensor, "weather_dependent")
            registry.async_remove(sensor)
            mqtt = MockConfigEntry(domain="mqtt")
            mqtt.add_to_hass(hass)
            esp = devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "esp")})
            main = registry.async_get_or_create("sensor", "mqtt", "espaltherma_source", config_entry=mqtt, device_id=esp.id).entity_id
            coordinator = self.runtime.tracker.coordinator
            hass.states.async_set(main, "online", coordinator.data.attrs)
            hass.config_entries.async_update_entry(self.entry, data={**self.entry.data, "source_sensor": main})
            self.quiet(coordinator)
            coordinator.source_entity, coordinator.data.source_entity_ids = main, (main,)
            self.water = registry.async_get_or_create("sensor", "mqtt", "espaltherma_lw_setpoint_main",
                                                      config_entry=mqtt, device_id=esp.id).entity_id
            self.sensor = self.water
            if kind == "onecta_bus":
                bus = devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "fixture_LWT")},
                                                  model="P1P2MQTT_bridge")
                self.sensor = registry.async_get_or_create("sensor", "mqtt", "P1P2MQTT_fixture_S0_Deviation_Heating_0",
                                                           config_entry=mqtt, device_id=bus.id).entity_id
            self.show()
            pick = dict(backend="onecta", operation="heating_offset", target=self.target, feedback=self.sensor)
            token = (await administer(hass, self.entry, user, {"action": "review", **pick}))["review_token"]
            await administer(hass, self.entry, user, {"action": "confirm", **pick, "review_token": token,
                                                      "same_physical_pump": True})
        self.show()
        self.ready()
        await self.scan()
        settings = edit(await self.do("read_profiles"), FEATURE, cooldown_hours=.5)
        await self.do("save_profile", **dict(settings, mode=mode))
        for n in range(31):
            ts = time.time() - 15 * 86400 + n * 43200
            for stamp in (ts - 1801, ts):
                await hass.async_add_executor_job(observe, self.runtime.journal, source(self.runtime, self.cycle),
                                                  stamp, stamp, 1 if n else 0, .4, True)
        self.freezer.tick(1900)          # the offset has been still for longer than the pause between two changes
        self.show()
        await self.scan()
        return self

    @staticmethod
    def quiet(coordinator):
        """Only the pilot publishes the readings and the cycle sensor, not DCM's own poll."""
        async def same():
            return coordinator.data

        coordinator._async_update_data = same
        coordinator.async_update_listeners = lambda: None

    def ready(self):
        coordinator = self.runtime.tracker.coordinator
        self.quiet(coordinator)
        coordinator._heat_loss = {"published": True}
        coordinator.indoor_temp_entity = "sensor.indoor"
        coordinator.backtest = {"history_days": 15, "blueprints": {FEATURE: {"days": 15}}}

    def show(self, control=None):
        """Every reading as it is now. control: what the controller shows when that differs."""
        states, value = self.hass.states, self.offset if control is None else control
        if self.kind == "p1p2_only":
            self.bridge(value)
        else:
            states.async_set(self.target, str(value), dict(min=-10, max=10, step=1, device_class="temperature_delta",
                                                           unit_of_measurement="K"))
        if self.sensor != self.water:
            states.async_set(self.sensor, str(self.offset), {"unit_of_measurement": "°C"})
        if self.follows:
            self.shift = self.offset
        states.async_set(self.water, str(self.curve + self.shift), {"unit_of_measurement": "°C"})
        # DCM's own refresh replaces the pilot's cycle sensor, so it is put back each time.
        states.async_set(self.cycle.entity_id, self.cycle.state, {**self.cycle.attributes, "automation": self.auto})
        data = self.entry.runtime_data.data
        data.last_sample_ts = data.last_success_ts = time.time()

    async def do(self, action, **kw):
        return await call(self.hass, self.entry, action, user=self.user, **kw)

    async def scan(self):
        self.runtime.schedule()
        await self.hass.async_block_till_done(wait_background_tasks=True)

    async def later(self, seconds, offset=None, control=None):
        self.freezer.tick(seconds)
        if offset is not None:
            self.offset = offset
        self.show(control)
        await self.scan()

    async def row(self):
        return await self.runtime.journal.read()

    def sent(self):
        return [float(w.data.get("value", w.data.get("temperature"))) for w in self.writes]

    async def allow(self):
        view = await self.do("planner_status")
        assert view.get("ticket"), (view, self.runtime.status)
        await self.do("select_" + view["configured"], ticket=view["ticket"])
        await self.scan()

    def set_auto(self, **values):
        self.auto = {**self.auto, **values}


@pytest.fixture
async def home(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    homes = []

    async def make(kind="onecta_esp", mode="act"):
        homes.append(await Home(hass, freezer, kind).build(tmp_path, monkeypatch, hass_admin_user.id, mode))
        return homes[0]

    yield make
    for item in homes:
        await hass.config_entries.async_unload(item.entry.entry_id)


@pytest.mark.parametrize("kind", HOMES)
async def test_a_step_is_confirmed_and_goes_back(home, kind):
    h = await home(kind)
    before = h.offset
    assert not h.writes                                   # nothing without the user's permission
    await h.allow()
    assert len(h.writes) == 1 and (await h.row()).phase == "sending", h.runtime.status
    wanted = h.sent()[0]
    assert abs(wanted - before) == 1
    await h.later(20, control=wanted)                     # the controller shows it, the heat pump does not yet
    assert (await h.row()).phase == "sending"
    await h.later(20, wanted)
    assert (await h.row()).phase == "held" and h.runtime.status["commissioning"]["state"] == "verified"
    assert (await h.do("read_profiles"))["profiles"][FEATURE]["effective"] == "act"
    h.curve += 2                                          # the weather moves the setpoint, not the offset
    await h.later(600)
    assert (await h.row()).phase == "held" and len(h.writes) == 1
    await h.later(1300)                                   # half an hour is the pause that was chosen
    assert h.sent() == [wanted, before] and (await h.row()).phase == "returning"
    await h.later(30, before)
    row = await h.row()
    assert row.phase == "active" and not row.command and row.autonomy       # allowed for the next step
    assert len(h.writes) == 2


async def test_stop_puts_the_own_offset_back_at_once(home):
    h = await home()
    before = h.offset
    await h.allow()
    await h.later(30, h.sent()[0])
    await h.do("stop_unattended")
    await h.scan()
    assert h.sent()[1:] == [before]
    await h.later(30, before)
    row = await h.row()
    assert row.phase == "restored" and not row.command and not row.autonomy
    assert h.runtime.status["mode"] == "off"


async def test_a_restart_goes_on_where_it_was(hass, home):
    h = await home()
    before = h.offset
    await h.allow()
    await h.later(30, h.sent()[0])
    assert await hass.config_entries.async_reload(h.entry.entry_id)
    h.runtime = h.entry.runtime_data.control.native
    h.ready()
    await h.later(30)
    assert (await h.row()).phase == "held" and len(h.writes) == 1
    await h.later(1900)
    assert h.sent()[1:] == [before]


async def test_a_heat_pump_that_does_not_follow_gets_its_offset_back(home):
    h = await home()
    before = h.offset
    await h.allow()
    h.follows = False
    await h.later(60, h.sent()[0])
    assert (await h.row()).phase == "sending"
    await h.later(900)
    assert h.sent()[1:] == [before] and Mandate.load(await h.row()).stopping
    await h.later(30, before)
    assert (await h.row()).command                        # no answer from the heat pump yet
    await h.later(1000)
    row = await h.row()
    assert row.phase == "restored" and not row.autonomy and len(h.writes) == 2


async def test_an_offset_from_someone_else_stays(home):
    h = await home()
    await h.allow()
    await h.later(30, h.sent()[0])
    await h.later(30, 4.0)
    assert (await h.row()).command                        # a cloud value can be old for a moment
    await h.later(301)
    row = await h.row()
    assert not row.command and not row.autonomy and len(h.writes) == 1


async def test_a_return_that_got_lost_is_sent_again(home):
    h = await home()
    before = h.offset
    await h.allow()
    await h.later(30, h.sent()[0])
    await h.do("stop_unattended")
    await h.scan()
    await h.later(901)
    assert h.sent()[1:] == [before, before] and (await h.row()).command


async def test_ask_waits_for_the_user_both_ways(home):
    h = await home(mode="ask")
    before = h.offset
    await h.allow()
    assert len(h.writes) == 1
    await h.later(30, h.sent()[0])
    await h.later(4000)
    assert len(h.writes) == 1
    await h.do("ask_return", ticket="0" * 32, error="stale_proposal")
    await h.do("ask_return", ticket=(await h.do("planner_status"))["ticket"])
    await h.scan()
    assert h.sent()[1:] == [before]
    await h.later(30, before)
    assert not (await h.row()).autonomy


async def test_a_warm_room_ends_the_step(home):
    h = await home()
    await h.allow()
    await h.later(30, h.sent()[0])
    prefs = json.loads((await h.row()).original)["inputs"]
    h.set_auto(room_c=None)
    await h.later(30)
    assert len(h.writes) == 1                             # no room temperature decides nothing
    h.set_auto(room_c=prefs["target_temp"])
    await h.later(30)
    assert len(h.writes) == 2


async def test_without_its_source_the_own_offset_goes_back(hass, home, monkeypatch):
    h = await home()
    before = h.offset
    await h.allow()
    await h.later(30, h.sent()[0])
    from custom_components.daikin_cycle_ml import planner_automation

    monkeypatch.setattr(planner_automation, "_cycle_states", lambda hass: {})
    await h.later(900)
    assert len(h.writes) == 1
    await h.later(1000)
    assert h.sent()[1:] == [before]
    await h.later(1801, before)
    assert not (await h.row()).command


async def test_an_unavailable_controller_keeps_the_way_back(hass, home):
    h = await home()
    await h.allow()
    await h.later(30, h.sent()[0])
    hass.states.async_set(h.target, "unavailable")
    h.freezer.tick(4000)
    await h.scan()
    assert (await h.row()).command and len(h.writes) == 1
    assert h.runtime.status["reason"] == "target_offline"
    await h.later(30)
    assert len(h.writes) == 2


async def test_a_signing_gateway_keeps_its_own_way(home):
    h = await home()
    assert own.eligible(h.runtime, "onecta", h.sensor)
    h.runtime.live.field.sources[FEATURE] = object()
    assert not own.eligible(h.runtime, "onecta", h.sensor)
    del h.runtime.live.field.sources[FEATURE]
    assert not own.eligible(h.runtime, "espaltherma_v2", h.sensor)


async def test_a_refused_command_is_followed_up(hass, home, caplog, monkeypatch):
    h = await home()
    before = h.offset
    monkeypatch.setattr(own, "announcer", lambda runtime: None)

    async def refuse(call):
        h.writes.append(call)
        raise HomeAssistantError("cloud is down")

    hass.services.async_register("number", "set_value", refuse)
    await h.allow()
    assert "refused a command" in caplog.text and (await h.row()).phase == "sending"
    await h.later(901)                                    # nothing changed: the own offset goes out once more
    assert h.sent()[1:] == [before]
    await h.later(901)
    row = await h.row()
    assert not row.command and not row.autonomy and len(h.writes) == 2


async def test_the_return_does_not_wait_for_a_lost_reading(hass, home):
    h = await home()
    before = h.offset
    await h.allow()
    await h.later(30, h.sent()[0])
    hass.states.async_set(h.water, "unavailable", {"unit_of_measurement": "°C"})
    await h.do("stop_unattended")
    await h.scan()
    assert h.sent()[1:] == [before]


async def test_a_new_energy_plan_ends_the_step(home, monkeypatch):
    h = await home()
    await h.allow()
    await h.later(30, h.sent()[0])
    monkeypatch.setattr(own.emhass_loop, "identity", lambda request: "another plan")
    await h.later(30)
    assert len(h.writes) == 2


async def test_a_planned_preheat_keeps_its_step(home):
    h = await home()
    await h.allow()
    await h.later(30, h.sent()[0])
    row = await h.row()
    prefs, command = json.loads(row.original)["inputs"], json.loads(row.command)
    target = prefs["target_temp"]
    command["heat"] = dict(power_step=1, room_c=target - .1, room_peak_c=target - .1, room_ceiling_c=target + 3)
    await h.runtime.journal.advance(row, "held", command=own.encode(command))
    h.set_auto(room_c=target - .1)
    await h.later(30)
    assert len(h.writes) == 1
    h.set_auto(room_c=target + .5)
    await h.later(30)
    assert len(h.writes) == 2


async def test_without_its_administrator_comfort_trim_stops(home, hass_admin_user):
    h = await home()
    before = h.offset
    await h.allow()
    await h.later(30, h.sent()[0])
    hass_admin_user.is_active = False
    await h.later(30)
    assert h.sent()[1:] == [before] and Mandate.load(await h.row()).stopping


async def test_between_two_steps_it_waits_and_can_stop(home, monkeypatch):
    h = await home()
    before = h.offset
    await h.allow()
    await h.later(30, h.sent()[0])
    await h.later(1900)
    await h.later(30, before)
    assert not (await h.row()).command
    h.runtime.trim_checked = 0
    assert not await own.rescue(h.runtime)                # nothing is open
    monkeypatch.setattr(own, "permits", lambda *args: False)
    await h.later(1900)
    assert h.runtime.status["autonomous"] == "idle" and h.runtime.status["reason"] == "no_safe_step"
    h.set_auto(defrost=True)
    await h.later(30)
    assert h.runtime.status["reason"] == "heating_protection" and len(h.writes) == 2
    await h.do("stop_unattended")
    await h.scan()
    row = await h.row()
    assert row.phase == "restored" and not row.autonomy and len(h.writes) == 2


async def test_rescue_leaves_a_signed_change_alone(home):
    h = await home()
    await h.allow()
    await h.later(30, h.sent()[0])
    row = await h.row()
    await h.runtime.journal.advance(row, "held", autonomy=replace(Mandate.load(row), self_checked=False).dump())
    h.runtime.trim_checked = 0
    assert not await own.rescue(h.runtime) and len(h.writes) == 1


async def test_nothing_is_sent_when_the_check_says_no(home, monkeypatch):
    h = await home()
    monkeypatch.setattr(Autonomous, "veto", lambda self: "night_setback")
    await h.allow()
    assert h.runtime.status["reason"] == "night_setback" and not h.writes
    monkeypatch.setattr(Autonomous, "veto", lambda self: "unsupported_preferences")
    await h.later(30)
    assert h.runtime.status["reason"] == "unsupported_preferences" and not h.writes
