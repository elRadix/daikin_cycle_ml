"""#1072: with only a P1/P2 bridge, suggest J7 while the bridge sends no raw bus messages."""
from __future__ import annotations

import re
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from custom_components.daikin_cycle_ml import native_p1p2_receipts as receipts
from custom_components.daikin_cycle_ml import repairs
from custom_components.daikin_cycle_ml.const import DOMAIN
from tests.test_1334_adapter_isolation import _device, _role
from tests.test_1461_p1p2_review import attach_receipts, confirm
from tests.test_1462_p1p2_raw_receipts import TOPIC, administer_remove, frame
from tests.test_1561_p1p2_only import bridge_only

WAIT = receipts.RAW_WAIT_S


class Bridge:
    """A connected offset on a P1/P2-only installation. Its decoded readings keep coming."""

    def __init__(self, hass, site, receiver, freezer):
        self.hass, self.site, self.rx, self.freezer = hass, site, receiver, freezer
        self.coordinator = NS(source_type="p1p2")

    def check(self, *, alive=True):
        if alive:
            flow = self.hass.states.get(self.site.water)
            self.hass.states.async_set(flow.entity_id, flow.state, flow.attributes, force_update=True)
        repairs._check_p1p2_no_raw(self.hass, self.site.entry.entry_id, self.coordinator)
        return ir.async_get(self.hass).async_get_issue(DOMAIN, f"p1p2_no_raw_messages_{self.site.entry.entry_id}")

    def after(self, seconds, **kwargs):
        self.freezer.tick(seconds)
        return self.check(**kwargs)

    def send(self, payload, *, retain=False):
        self.rx.receive(NS(topic=TOPIC, subscribed_topic=TOPIC, qos=0, retain=retain, payload=payload))


@pytest.fixture
async def bridge(hass, freezer, monkeypatch):
    site = bridge_only(hass)
    pair = await confirm(hass, site)
    attach_receipts(hass, site, monkeypatch, freezer)
    receiver = receipts.registered(hass, pair.binding)
    receiver.heard = 0.0
    receiver.connection(True)
    return Bridge(hass, site, receiver, freezer)


async def test_shown_after_the_wait_and_cleared_by_a_raw_message(hass, bridge):
    assert bridge.check() is None
    assert bridge.after(WAIT) is None
    issue = bridge.after(1)
    assert issue.severity is ir.IssueSeverity.WARNING and not issue.is_fixable
    assert issue.translation_placeholders == {"minutes": "10", "topic": "P1P2/W/P1P2MQTT/fixture"}
    assert issue.learn_more_url.endswith("/docs/CONTROL.md#comfort-trim-with-p1p2-alone")
    bridge.send(frame(int(time.time())), retain=True)
    bridge.send("R ESPuptime 10")
    assert bridge.check() is not None
    bridge.send(frame(int(time.time())))
    assert bridge.check() is None
    assert bridge.after(WAIT) is None
    assert bridge.after(1) is not None


async def test_raw_messages_with_a_wrong_clock_do_not_need_j7(hass, bridge):
    bridge.freezer.tick(WAIT + 1)
    bridge.send(frame(int(time.time()) - 3600))
    assert not bridge.rx.receipts
    assert bridge.check() is None


async def test_a_reconnect_or_silent_bridge_decides_nothing(hass, bridge):
    assert bridge.after(WAIT + 1, alive=False) is None
    shown = bridge.check()
    assert shown is not None
    bridge.rx.connection(False)
    assert bridge.after(WAIT + 1) == shown
    bridge.rx.connection(True)
    assert bridge.check() == shown
    assert bridge.after(WAIT + 1, alive=False) == shown


@pytest.mark.parametrize("other", ["espaltherma", "onecta"])
async def test_not_shown_with_another_source(hass, bridge, other):
    assert bridge.after(WAIT + 1) is not None
    if other == "onecta":
        entity = _role(hass, _device(hass, "daikin_onecta", "cloud"), "climate", "gw_climate", None, state="heat")
    else:
        entity = bridge.site.role(bridge.site.device("ESPAltherma", "ESP32"), "sensor", "espaltherma", "esp", "online")
    assert bridge.check() is None
    er.async_get(hass).async_update_entity(entity, disabled_by=er.RegistryEntryDisabler.USER)
    assert bridge.check() is not None


async def test_not_shown_when_dcm_reads_another_source_or_nothing_is_connected(hass, bridge):
    assert bridge.after(WAIT + 1) is not None
    bridge.coordinator.source_type = "monolithic"
    assert bridge.check() is None
    bridge.coordinator.source_type = "p1p2"
    assert bridge.check() is not None
    await administer_remove(hass, bridge.site)
    receipts.close(NS(hass=hass, raw_p1p2=bridge.rx))
    assert bridge.check() is None


async def test_runs_with_the_other_repair_checks(hass, bridge, monkeypatch):
    seen = []
    monkeypatch.setattr(repairs, "_check_p1p2_no_raw", lambda *args: seen.append(args))
    coordinator = NS(source_type="p1p2", dhw_present=True, entry=bridge.site.entry)
    await repairs.async_check_repairs(hass, bridge.site.entry.entry_id, NS(missing_attrs=[]), coordinator)
    assert seen == [(hass, bridge.site.entry.entry_id, coordinator)]


def test_the_linked_section_exists_and_names_the_same_step():
    text = (Path(__file__).resolve().parents[1] / "docs/CONTROL.md").read_text(encoding="utf-8")
    section = text.split("\n## Comfort trim with P1/P2 alone\n", 1)[1].split("\n## ", 1)[0]
    anchor = re.sub(r"[^a-z0-9 -]", "", "comfort trim with p1/p2 alone").replace(" ", "-")
    assert repairs.P1P2_RAW_GUIDE.endswith("#" + anchor)
    assert "`J7`" in section and "`P1P2/W/P1P2MQTT/bridge0`" in section and "`J2`" in section
