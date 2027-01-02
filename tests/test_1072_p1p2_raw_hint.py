"""#1072: requested offset control on P1/P2 alone suggests J7 while the bridge leaves out raw bus messages."""
from __future__ import annotations

import re
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from custom_components.daikin_cycle_ml import native_pairing as pairing
from custom_components.daikin_cycle_ml import native_p1p2_receipts as receipts
from custom_components.daikin_cycle_ml import repairs
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator, DataSnapshot
from custom_components.daikin_cycle_ml.native_profiles import HOT, PRICE, ROOM, SUN, TRIM, offset_requested
from tests.test_1086_live_provider import blueprint, call, real_reload  # noqa: F401
from tests.test_1086_nc1_trim_shadow import prepare
from tests.test_1086_profiles import edit
from tests.test_1334_adapter_isolation import _device, _role
from tests.test_1461_p1p2_review import confirm
from tests.test_1462_p1p2_raw_receipts import TOPIC, frame
from tests.test_1561_p1p2_only import bridge_only

WAIT = receipts.RAW_WAIT_S


def shown(hass, entry):
    return ir.async_get(hass).async_get_issue(DOMAIN, f"p1p2_no_raw_messages_{entry.entry_id}")


class Bridge:
    """A connected offset on a P1/P2-only installation, with a function that the user set to Automatic."""

    def __init__(self, hass, site, pair, freezer):
        self.hass, self.site, self.entry, self.freezer = hass, site, site.entry, freezer
        self.runtime = NS(hass=hass, entry=site.entry, current=lambda: True, schedule=lambda: None,
                          offset_requested=True, raw_p1p2_blocker="")
        self.rx = self.runtime.raw_p1p2 = receipts.Receiver(self.runtime, pair, TOPIC, receipts.ZoneInfo("UTC"))
        self.rx.connection(True)
        self.coordinator = NS(source_type="p1p2", control=NS(native=self.runtime))

    def check(self):
        repairs.sync_p1p2_raw_repair(self.hass, self.entry.entry_id, self.coordinator)
        return shown(self.hass, self.entry)

    def after(self, seconds, *, alive=True):
        """Polls every 30 s. A working bridge keeps sending its decoded readings."""
        while seconds > 0:
            self.freezer.tick(min(seconds, 30))
            seconds -= 30
            if alive:
                flow = self.hass.states.get(self.site.water)
                self.hass.states.async_set(flow.entity_id, flow.state, flow.attributes, force_update=True)
            self.check()
        return self.check()

    def send(self, payload, *, retain=False):
        self.rx.receive(NS(topic=TOPIC, subscribed_topic=TOPIC, qos=0, retain=retain, payload=payload))

    def bus(self):
        self.send(frame(int(time.time())))

    def pseudo(self):
        self.send(frame(int(time.time()), budget=100))


@pytest.fixture
async def bridge(hass, freezer):
    site = bridge_only(hass)
    found = Bridge(hass, site, await confirm(hass, site), freezer)
    assert found.check() is None
    return found


async def test_shown_after_the_wait_and_cleared_by_both_kinds(bridge):
    assert bridge.after(WAIT) is None
    issue = bridge.after(1)
    assert issue.severity is ir.IssueSeverity.WARNING and not issue.is_fixable
    assert issue.translation_placeholders == {"minutes": "10", "topic": "P1P2/W/P1P2MQTT/fixture"}
    assert issue.learn_more_url == repairs.P1P2_RAW_GUIDE
    bridge.send(frame(int(time.time())), retain=True)
    bridge.send("R ESPuptime 10")
    bridge.bus()
    assert bridge.check() is not None
    bridge.pseudo()
    assert bridge.check() is None


@pytest.mark.parametrize("sent", ["bus", "pseudo"])
async def test_one_kind_alone_is_not_enough(bridge, sent):
    """J3 leaves out the pseudo packets with the write budget, J6 the answers on the bus."""
    for _ in range(int(WAIT // 30)):
        getattr(bridge, sent)()
        assert bridge.after(30) is None
    getattr(bridge, sent)()
    assert bridge.after(1) is not None


@pytest.mark.parametrize("stamp", ["2020-01-01 00:00:00", "ESPuptime        10"])
async def test_frames_without_a_usable_time_count_as_raw_traffic_only(bridge, stamp):
    assert bridge.after(WAIT + 1) is not None
    for kind in ({}, {"budget": 100}):
        bridge.send(re.sub(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", stamp, frame(int(time.time()), **kind)))
    assert bridge.check() is None
    assert not bridge.rx.receipts


async def test_a_bridge_outage_restarts_the_wait(bridge):
    assert bridge.after(WAIT * 2, alive=False) is None
    assert bridge.after(WAIT) is None
    assert bridge.after(31) is not None


async def test_an_mqtt_reconnect_restarts_the_wait(bridge):
    assert bridge.after(WAIT) is None
    bridge.rx.connection(False)
    assert bridge.after(WAIT) is None
    bridge.rx.connection(True)
    assert bridge.after(WAIT) is None
    assert bridge.after(31) is not None


async def test_an_mqtt_reconnect_between_two_polls_restarts_the_wait(bridge):
    assert bridge.after(WAIT) is None
    bridge.rx.connection(False)
    bridge.rx.connection(True)
    assert bridge.after(WAIT) is None
    assert bridge.after(31) is not None


async def test_an_outage_or_reconnect_keeps_the_ignored_issue(hass, bridge):
    assert bridge.after(WAIT + 1) is not None
    ir.async_ignore_issue(hass, DOMAIN, f"p1p2_no_raw_messages_{bridge.entry.entry_id}", True)
    ignored = shown(hass, bridge.entry)
    assert bridge.after(WAIT, alive=False) == ignored
    bridge.rx.connection(False)
    assert bridge.check() == ignored
    bridge.rx.connection(True)
    assert bridge.after(WAIT + 31) == ignored


async def test_setup_keeps_the_issue_until_the_functions_are_read(hass, bridge):
    assert bridge.after(WAIT + 1) is not None
    bridge.coordinator.control = None
    assert bridge.check() is not None
    bridge.coordinator.control = NS(native=NS(offset_requested=None))
    assert bridge.check() is not None
    bridge.coordinator.control = NS(native=NS(offset_requested=True, raw_p1p2=None, raw_p1p2_blocker="bridge_mapping"))
    assert bridge.check() is not None
    bridge.coordinator.control.native.raw_p1p2_blocker = ""       # the user disconnected the offset
    assert bridge.check() is None


async def test_monitoring_never_shows_it_and_a_request_does_at_once(bridge):
    bridge.runtime.offset_requested = False
    assert bridge.after(WAIT + 1) is None
    bridge.runtime.offset_requested = True
    assert bridge.check() is not None
    bridge.runtime.offset_requested = False
    assert bridge.check() is None


@pytest.mark.parametrize("other", ["espaltherma", "own_base_topic", "onecta"])
async def test_another_source_clears_it_also_during_a_reconnect(hass, bridge, other):
    assert bridge.after(WAIT + 1) is not None
    bridge.rx.connection(False)
    if other == "onecta":
        entity = _role(hass, _device(hass, "daikin_onecta", "cloud"), "climate", "gw_climate", None, state="heat")
    else:
        device = bridge.site.device("Attic", "ESP32")
        if other == "own_base_topic":
            dr.async_get(hass).async_update_device(device.id, manufacturer="ESPAltherma")
        entity = bridge.site.role(device, "sensor", "attic" if other == "own_base_topic" else "espaltherma", "esp", "online")
    assert bridge.check() is None
    er.async_get(hass).async_update_entity(entity, disabled_by=er.RegistryEntryDisabler.USER)
    bridge.rx.connection(True)
    assert bridge.after(WAIT + 31) is not None


async def test_another_configured_source_clears_it(bridge):
    assert bridge.after(WAIT + 1) is not None
    bridge.coordinator.source_type = "monolithic"
    assert bridge.check() is None


async def test_each_installation_has_its_own_issue(hass, bridge, freezer):
    assert bridge.after(WAIT + 1) is not None
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    other = MockConfigEntry(domain=DOMAIN, data={"source_type": "p1p2"})
    other.add_to_hass(hass)
    quiet = NS(source_type="p1p2", control=NS(native=NS(offset_requested=False)))
    repairs.sync_p1p2_raw_repair(hass, other.entry_id, quiet)
    assert shown(hass, other) is None and bridge.check() is not None


async def test_a_frozen_tick_still_clears_it(hass, bridge):
    """Compressor data that is away freezes the normal tick, and only the source checks run."""
    assert bridge.after(WAIT + 1) is not None
    bridge.bus()
    bridge.pseudo()
    frozen = NS(**vars(bridge.coordinator), hass=hass, entry=bridge.entry, options={}, source_entity=bridge.site.water,
                _source_outage=None)
    await DaikinCycleMLCoordinator._async_dispatch_alerts(frozen, DataSnapshot(), source_only=True)
    assert shown(hass, bridge.entry) is None


async def test_a_failing_check_does_not_stop_the_tick(hass, bridge, caplog):
    bridge.runtime.raw_p1p2 = object()
    assert bridge.check() is None
    assert "P1/P2 raw message repair check failed" in caplog.text


@pytest.mark.parametrize(("name", "change", "wanted"), [
    (TRIM, {}, True), (SUN, {}, True), (PRICE, {"mode": "ask"}, True),
    (SUN, {"values": {"method": "offset"}}, True), (PRICE, {"values": {"method": "room"}}, False),
    (TRIM, {"mode": "advise"}, False), (SUN, {"mode": "off"}, False), (TRIM, {"source": "imported"}, False),
    (TRIM, {"unsuitable": "fixed_water"}, False), (ROOM, {}, False), (HOT, {}, False),
])
def test_only_a_requested_offset_function_counts(name, change, wanted):
    assert offset_requested({name: {"source": "native", "mode": "act", "values": {}, **change}}) is wanted


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_real_request_and_reload(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    """The registered integration: pairing alone is silent, Automatic is the request, a reload keeps Ignore."""
    async def subscribe(*_args, **_kwargs):
        return lambda: None

    monkeypatch.setattr(receipts.mqtt, "async_subscribe", subscribe)
    monkeypatch.setattr(receipts.mqtt, "async_subscribe_connection_status", lambda *_: lambda: None)
    monkeypatch.setattr(receipts.mqtt, "is_connected", lambda _: True)
    entry, *_ = await prepare(hass, tmp_path, standalone=True)
    site = bridge_only(hass)
    await hass.config_entries.async_remove(site.entry.entry_id)
    hass.config_entries.async_update_entry(entry, data={
        **entry.data, "p1p2_map": {"lw_setpoint": site.water, "flow": site.flow}})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    user = hass_admin_user.id

    async def command(action, **values):
        return await call(hass, entry, action, user=user, **values)

    async def scan():
        entry.runtime_data.control.native.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        return entry.runtime_data.control.native

    async def polled(seconds):
        for _ in range(int(seconds // 30) + 1):
            freezer.tick(30)
            hass.states.async_set(site.water, "31.0", hass.states.get(site.water).attributes, force_update=True)
            repairs.sync_p1p2_raw_repair(hass, entry.entry_id, entry.runtime_data)
        return shown(hass, entry)

    offered = await pairing.administer(hass, entry, user, {"action": "review", **site.pick})
    await pairing.administer(hass, entry, user, {
        "action": "confirm", **site.pick, "same_physical_pump": True, "review_token": offered["review_token"]})
    runtime = await scan()
    assert runtime.raw_p1p2 is not None and runtime.offset_requested is False
    assert await polled(WAIT + 60) is None

    await command("save_profile", **dict(edit(await command("read_profiles"), SUN), mode="act"))
    runtime = await scan()
    assert runtime.offset_requested is True
    assert runtime.status["functions"].get(SUN) != "confirmed"      # nothing is authorized or confirmed yet
    assert await polled(0) is not None

    ir.async_ignore_issue(hass, DOMAIN, f"p1p2_no_raw_messages_{entry.entry_id}", True)
    ignored = shown(hass, entry)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.runtime_data.control.native is not runtime
    assert shown(hass, entry) == ignored
    await scan()
    assert await polled(WAIT + 60) == ignored

    await command("save_profile", **dict(edit(await command("read_profiles"), SUN), mode="advise"))
    await scan()
    assert await polled(0) is None
    await hass.config_entries.async_unload(entry.entry_id)


def test_the_linked_section_exists_and_names_the_same_steps():
    text = (Path(__file__).resolve().parents[1] / "docs/CONTROL.md").read_text(encoding="utf-8")
    section = text.split("\n## Comfort trim with P1/P2 alone\n", 1)[1].split("\n## ", 1)[0]
    anchor = re.sub(r"[^a-z0-9 -]", "", "comfort trim with p1/p2 alone").replace(" ", "-")
    assert repairs.P1P2_RAW_GUIDE.endswith("#" + anchor)
    for step in ("`J7`", "`P1P2/W/P1P2MQTT/bridge0`", "`J2`", "`D5`"):
        assert step in section


async def test_a_bridge_with_its_own_device_name_gets_its_own_command_topic(hass, freezer, monkeypatch):
    """Devices HC_LWT and HC_Bridge of bridge0: the topic needs the bridge name, not the device name."""
    from tests.test_1072_discovery_names import renamed

    async def subscribe(*_args, **_kwargs):
        return lambda: None

    monkeypatch.setattr(receipts.mqtt, "async_subscribe", subscribe)
    monkeypatch.setattr(receipts.mqtt, "async_subscribe_connection_status", lambda *_: lambda: None)
    monkeypatch.setattr(receipts.mqtt, "is_connected", lambda _: True)
    site = renamed(hass, "HC")
    bridge = Bridge(hass, site, await confirm(hass, site), freezer)
    bridge.runtime.raw_p1p2 = None
    await receipts.synchronize(bridge.runtime)
    assert bridge.runtime.raw_p1p2.topic == "P1P2/R/P1P2MQTT/bridge0"
    assert bridge.check() is None
    assert bridge.after(WAIT) is None
    assert bridge.after(1).translation_placeholders["topic"] == "P1P2/W/P1P2MQTT/bridge0"
