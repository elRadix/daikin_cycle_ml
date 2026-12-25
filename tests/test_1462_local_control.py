"""Comfort Trim over P1/P2 alone: the heat pump's own answer confirms every step (#1462)."""
import json
import time
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import native_p1p2_receipts as receipts
from custom_components.daikin_cycle_ml.engine.control_tracker import normalize
from custom_components.daikin_cycle_ml.native_pairing import administer, reviewed_p1p2
from custom_components.daikin_cycle_ml.native_standalone import FEATURE, route
from tests import loop_clock
from tests.test_1462_p1p2_gateway import crc8, mqtt_frame
from tests.test_1653_trim_self_checked import Home, blueprint, real_reload  # noqa: F401

pytestmark = [blueprint.HASS, pytest.mark.usefixtures("real_reload")]
TOPIC = "P1P2/R/P1P2MQTT/fixture"


class Local(Home):
    """offset and curve are the heat pump. Onecta has gone after the setup."""

    climate = answers = None

    async def connect(self, monkeypatch, *, proven=True, onecta=False):
        hass, registry = self.hass, er.async_get(self.hass)
        monkeypatch.setattr(receipts.mqtt, "is_connected", lambda _: True)
        self.answers = True
        mqtt = hass.config_entries.async_get_entry(registry.async_get(self.sensor).config_entry_id)
        bridge = dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id, model="P1P2MQTT_bridge",
                                                        identifiers={("mqtt", "fixture_Bridge")})
        self.budget = registry.async_get_or_create("number", "mqtt", "P1P2MQTT_fixture_S8_Write_Budget_8",
                                                   config_entry=mqtt, device_id=bridge.id).entity_id
        self.climate = registry.async_get_or_create(
            "climate", "mqtt", "P1P2MQTT_fixture_LWT_Heating", config_entry=mqtt,
            device_id=registry.async_get(self.sensor).device_id).entity_id
        self.show()
        pick = dict(backend="p1p2", operation="heating_offset", target=self.climate, feedback=self.sensor)
        token = (await administer(hass, self.entry, self.user, {"action": "review", **pick}))["review_token"]
        await administer(hass, self.entry, self.user, {"action": "confirm", **pick, "review_token": token,
                                                       "same_physical_pump": True})
        self.listen()
        self.writes = async_mock_service(hass, "climate", "set_temperature")
        if not onecta:
            await administer(hass, self.entry, self.user, {"action": "remove", "backend": "onecta",
                             "operation": "heating_offset", "target": self.target, "feedback": self.sensor})
        if proven:
            self.runtime.tracker.state[receipts.PROOF] = {"pair": self.receiver.pair.binding, "up": 1.0, "down": 1.0}
        await self.later(200)
        return self

    def listen(self):
        """What DCM does after a start: a new receiver that has seen nothing yet."""
        pair = reviewed_p1p2(self.hass, self.entry)
        self.receiver = self.runtime.raw_p1p2 = receipts.Receiver(self.runtime, pair, TOPIC, ZoneInfo("UTC"))
        self.hass.data.setdefault(receipts.KEY, {})[pair.binding] = self.receiver
        self.receiver.connection(True)

    def show(self, control=None):
        super().show(control)
        if self.climate:
            self.hass.states.async_set(self.climate, "heat", dict(
                temperature=self.offset if control is None else control, temperature_unit="°C", min_temp=-10,
                max_temp=10, target_temp_step=1))
            self.hass.states.async_set(self.budget, "100")

    def bus(self):
        """The three frames that count, as the bridge reports them now."""
        now, sign = int(time.time()), lambda v: abs(int(v)) | (16 if v < 0 else 0)
        water = round((self.curve + self.offset) * 10)
        raw = (bytes.fromhex("400014") + bytes(8) + bytes([sign(self.offset)]) + bytes(6)
               + bytes([water // 10, water % 10]) + bytes(2))
        answer = mqtt_frame(now, topic=TOPIC)
        answer.payload = answer.payload.split(b": ")[0] + b": " + (raw + bytes([crc8(raw)])).hex().upper().encode()
        for message in (mqtt_frame(now, topic=TOPIC, budget=100), mqtt_frame(now, topic=TOPIC, offset=sign(self.offset)),
                        *([answer] if self.answers else [])):
            self.receiver.receive(NS(topic=TOPIC, subscribed_topic=TOPIC, retain=False, qos=0,
                                     payload=message.payload.decode()))

    async def later(self, seconds, offset=None, control=None):
        if not self.climate:
            return await super().later(seconds, offset, control)
        if offset is not None:
            self.offset = offset
        for _ in range(0, seconds, 10):
            self.freezer.tick(10)
            self.show(control)
            self.bus()
        await self.scan()


@pytest.fixture
async def home(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    homes = []

    async def nothing(_runtime):
        """The test feeds the receiver itself."""

    async def make(mode="act", **kw):
        h = Local(hass, freezer)
        homes.append(await h.build(tmp_path, monkeypatch, hass_admin_user.id, mode))
        monkeypatch.setattr(receipts, "synchronize", nothing)
        return await h.connect(monkeypatch, **kw)

    yield make
    for item in homes:
        await hass.config_entries.async_unload(item.entry.entry_id)


async def test_p1p2_alone_sends_confirms_and_returns(home):
    h = await home()
    before = h.offset
    await h.allow()
    wanted = h.sent()[0]
    assert abs(wanted - before) == 1 and (await h.row()).phase == "sending"
    await h.later(30, wanted)
    assert (await h.row()).phase == "held", h.runtime.status
    await h.later(1900)
    assert h.sent() == [wanted, before] and (await h.row()).phase == "returning"
    await h.later(30, before)
    row = await h.row()
    assert row.phase == "active" and not row.command and row.autonomy and len(h.writes) == 2


async def test_receipt_without_the_water_target_is_no_proof(home):
    """The bus shows the new offset, but the heat pump keeps its water target."""
    h = await home()
    before = h.offset
    await h.allow()
    wanted = h.sent()[0]
    h.curve -= wanted - before
    await h.later(60, wanted)
    assert (await h.row()).phase == "sending"
    await h.later(900)
    assert h.sent() == [wanted, before] and (await h.row()).phase == "returning"
    h.curve += wanted - before
    await h.later(1000, before)                      # back on the bus, again without a change of the water target
    row = await h.row()
    assert row.phase == "returning" and row.command and len(h.writes) == 2     # open, and nothing is sent for show
    await h.later(200, wanted)                       # the way out: the user makes the step once by hand
    await h.later(60, before)
    assert (await h.row()).phase == "restored" and len(h.writes) == 2


async def test_a_change_the_heat_pump_never_took_ends_the_step(home):
    h = await home()
    before = h.offset
    await h.allow()
    await h.later(960)
    assert h.sent()[1:] == [before]
    await h.later(60)
    row = await h.row()
    assert row.phase == "restored" and not row.command


async def test_a_lost_answer_keeps_the_return_open(home):
    h = await home()
    before = h.offset
    await h.allow()
    await h.later(30, h.sent()[0])
    h.answers = False
    await h.do("stop_unattended")
    await h.scan()
    await h.later(700)                               # it does not wait forever for a still water target
    assert h.sent()[1:] == [before]
    await h.later(60, before)
    assert (await h.row()).phase == "returning" and json.loads((await h.row()).command)["before"] == before


async def test_a_restart_during_a_step_puts_the_own_offset_back(home):
    h = await home()
    before = h.offset
    await h.allow()
    h.listen()                                       # started again: the change itself was not seen
    await h.later(200, h.sent()[0])
    assert (await h.row()).phase == "sending"
    await h.later(900)
    assert h.sent()[1:] == [before]
    await h.later(60, before)
    assert (await h.row()).phase == "restored"


async def test_it_waits_while_the_weather_moves_the_water_target(home):
    h = await home()
    await h.allow()
    before, wanted = h.offset, h.sent()[0]
    await h.later(30, wanted)
    h.curve += 1
    await h.later(20)
    await h.do("stop_unattended")
    await h.scan()
    assert len(h.writes) == 1 and h.runtime.status["reason"] == "water_target_moving"
    await h.later(150)
    assert h.sent()[1:] == [before]
    await h.later(30, before)
    assert (await h.row()).phase == "restored"


async def test_onecta_goes_first_until_this_heat_pump_has_shown_both_ways(home):
    h = await home(proven=False, onecta=True)
    cycle = h.hass.states.get(h.cycle.entity_id)
    assert route(h.runtime, cycle)[:2] == ("onecta", h.target)
    own = h.offset
    await h.later(60, own + 1)
    assert route(h.runtime, cycle)[0] == "onecta"
    await h.later(200)
    await h.later(60, own)
    assert route(h.runtime, cycle)[:2] == ("p1p2", h.climate)
    proof = h.runtime.tracker.state[receipts.PROOF]
    assert normalize({receipts.PROOF: proof})[receipts.PROOF] == proof            # kept over a restart
    h.runtime.live.field.sources[FEATURE] = object()                              # a gateway keeps its own way
    assert route(h.runtime, cycle)[0] == "p1p2"
    del h.runtime.live.field.sources[FEATURE]


async def test_without_proof_p1p2_alone_offers_nothing(home):
    h = await home(proven=False)
    view = await h.do("planner_status")
    assert not view.get("ticket") and view["reason"] == "p1p2_step_needed", view


async def test_a_bridge_that_is_gone_does_not_delay_the_return(home):
    h = await home()
    before = h.offset
    await h.allow()
    await h.later(30, h.sent()[0])
    assert (await h.row()).phase == "held"
    h.hass.data[receipts.KEY].clear()
    await h.do("stop_unattended")
    await h.scan()
    assert h.sent()[1:] == [before]
    row = await h.row()
    assert row.phase == "returning" and row.command                               # sent, but not confirmed


async def test_two_different_answers_in_one_second_count_for_nothing(home):
    h = await home()
    assert h.receiver.answers
    h.curve += 1
    h.bus()
    assert not h.receiver.answers
    await h.later(200)
    assert h.receiver.answers[-1].water == h.curve + h.offset


@pytest.mark.parametrize("returning", [False, True])
@pytest.mark.parametrize("failure", ["conflict", "disconnect", "gap", "contrary", "reappears"])
async def test_invalidated_unit_answer_cannot_settle(home, returning, failure):
    """The bus changes before settlement runs; the journal needs current proof."""
    h = await home()
    before = h.offset
    await h.allow()
    wanted = h.sent()[0]
    if returning:
        await h.later(30, wanted)
        await h.later(1900)
        assert (await h.row()).phase == "returning"
    old, new = (wanted, before) if returning else (before, wanted)
    initial_phase = "returning" if returning else "sending"
    proof = dict(h.runtime.tracker.state[receipts.PROOF])

    def feed(seconds):
        h.freezer.tick(seconds)
        h.show()
        h.bus()

    h.offset = new
    feed(2)
    feed(2)
    assert h.receiver.step is not None
    if failure == "disconnect":
        h.receiver.connection(False)
        h.receiver.connection(True)
    h.curve += old - new
    feed(0 if failure == "conflict" else 32 if failure == "gap" else 1)
    feed(1)
    if failure == "reappears":
        h.curve -= old - new
        feed(2)
        feed(2)
    assert h.receiver.step is None
    assert h.runtime.tracker.state[receipts.PROOF] == proof
    await h.scan()
    row = await h.row()
    assert row.phase == initial_phase and row.command
    assert len(h.writes) == (2 if returning else 1)


async def test_late_new_step_is_not_the_original_command(home):
    h = await home()
    await h.allow()
    wanted = h.sent()[0]
    await h.later(60)  # command still not applied; baseline remains steady
    await h.later(30, wanted)
    assert h.receiver.step is not None
    assert (await h.row()).phase == "sending"
