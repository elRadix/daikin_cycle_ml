"""Native authorization and link regressions found on beta at 8b1ec9051fd2."""
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import native_live, native_notification_link, native_reserve
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.native_actions import Change
from custom_components.daikin_cycle_ml.native_pause import HOUR_S, HOURS, Pauses
from custom_components.daikin_cycle_ml.native_profiles import ROOM, SUN
from custom_components.daikin_cycle_ml.native_provider import Blocked


async def test_notification_link_replaces_stale_target(hass):
    for entry_id in ("first", "second"):
        MockConfigEntry(domain=DOMAIN, entry_id=entry_id).add_to_hass(hass)
    path = "/mine/2?kiosk=1&dcm_tab=water&dcm_entry=second&dcm_at=1"
    result = await native_notification_link.link(hass, "first", path, "today", 10.)
    assert parse_qs(urlsplit(result).query) == {
        "kiosk": ["1"], "dcm_tab": ["today"], "dcm_entry": ["first"], "dcm_at": ["10"],
    }


def test_dashboard_offer_does_not_survive_elapsed_deadline(monkeypatch):
    clock = SimpleNamespace(wall=1000., tick=5.)
    monkeypatch.setattr(native_live, "time", SimpleNamespace(
        time=lambda: clock.wall, monotonic=lambda: clock.tick))
    live = native_live.Live()
    change = Change("number.offset", 0, 1, "number.set_value", "value")
    live.offer(SUN, "request", change, False, until=1100., begin=1050.)
    ticket = live.offers[SUN].ticket
    clock.tick = 106.
    with pytest.raises(Blocked, match="no_current_proposal"):
        live.answer({"feature": SUN, "action": "function_approve", "ticket": ticket})
    assert not live.held


def test_restored_pause_is_not_discarded_after_clock_rollback():
    pauses = Pauses()
    assert pauses.start(ROOM, 1000.)
    restored = Pauses()
    restored.load(pauses.until, 900.)
    assert restored.active(900.) == {ROOM: 900. + HOURS[ROOM] * HOUR_S}


@pytest.mark.parametrize("spare", [False, True])
async def test_reserve_debounce_uses_elapsed_time(monkeypatch, spare):
    clock = SimpleNamespace(wall=1000., tick=5.)
    monkeypatch.setattr(native_reserve, "time", SimpleNamespace(
        time=lambda: clock.wall, monotonic=lambda: clock.tick))
    main = {"binding": "main", "backend": "onecta", "target": "climate.main"}
    alt = {"binding": "spare", "backend": "p1p2", "target": "climate.spare"}
    runtime = SimpleNamespace(reserve_clock={}, journal=object(), notifications=Mock())
    state = SimpleNamespace(state="heat" if spare else "unavailable")
    hass = SimpleNamespace(states=SimpleNamespace(get=lambda _: state),
                           async_add_executor_job=AsyncMock())
    adapter = SimpleNamespace(runtime=runtime, name=ROOM, hass=hass, holding=False,
                              permit={"binding": "spare" if spare else "main",
                                      "reserve": {"main": main, "spare": alt}})
    monkeypatch.setattr(native_reserve, "_ready", lambda *_: "heat")
    assert not await native_reserve.follow(adapter, 1)
    clock.wall += 3600.
    clock.tick += 10.
    assert not await native_reserve.follow(adapter, 1)
    hass.async_add_executor_job.assert_not_awaited()
    clock.tick += native_reserve.STABLE_S if spare else native_reserve.OFFLINE_S
    assert await native_reserve.follow(adapter, 1)
    hass.async_add_executor_job.assert_awaited_once()


async def test_expired_early_approval_cannot_enter_fleet_evidence(hass, tmp_path, freezer):
    from tests.test_1086_live_routes import site

    site_data = await site(hass, tmp_path, freezer, SUN)
    live = site_data.owner
    now = time.time()
    change = Change("number.hp", 0, 1, "number.set_value", "value")
    live.offer(SUN, "request", change, False, until=now + 5., begin=now + 1.)
    live.answer({"feature": SUN, "action": "function_approve", "ticket": live.offers[SUN].ticket})
    adapter = native_live.Adapter(live, site_data.runtime, site_data.cycle, SUN,
                                  site_data.stored[SUN], site_data.profiles[SUN], site_data.local)
    assert adapter.read().held_intent == "request"
    freezer.tick(6.)
    # An idle integration may miss its finish() scan before consent expires.
    assert adapter.read().held_intent == ""


def test_offer_renewal_and_rollback_fail_closed(monkeypatch):
    clock = SimpleNamespace(wall=1000., tick=5.)
    monkeypatch.setattr(native_live, "time", SimpleNamespace(
        time=lambda: clock.wall, monotonic=lambda: clock.tick))
    live = native_live.Live()
    change = Change("number.offset", 0, 1, "number.set_value", "value")
    live.offer(SUN, "request", change, False, until=1100., begin=1050.)
    previous = live.offers[SUN]
    live.offer(SUN, "request", change, False, until=1100., begin=1050.)
    assert live.offers[SUN] == previous
    clock.wall -= 1.
    with pytest.raises(Blocked, match="no_current_proposal"):
        live.answer({"feature": SUN, "action": "function_approve", "ticket": previous.ticket})
    live.offer(SUN, "request", change, False, until=1100., begin=1050.)
    assert live.offers[SUN].ticket != previous.ticket
    ticket = live.offers[SUN].ticket
    live.answer({"feature": SUN, "action": "function_approve", "ticket": ticket})
    assert live.held_intent(SUN, clock.wall) == "request"
    clock.tick += 102.
    assert live.held_intent(SUN, clock.wall) == ""


async def test_notification_link_strips_old_device_for_one_pump(hass):
    MockConfigEntry(domain=DOMAIN, entry_id="first").add_to_hass(hass)
    path = "/mine/2?dcm_entry=second&kiosk=1&&"
    result = await native_notification_link.link(hass, "first", path, "today", 10.)
    assert result == "/mine/2?kiosk=1&dcm_tab=today&dcm_at=10"


@pytest.mark.parametrize("closed", [True, False])
async def test_notification_unload_during_dashboard_lookup_does_not_deliver(hass, monkeypatch, closed):
    from custom_components.daikin_cycle_ml.native_notification_center import Entry
    from tests.test_1433_native_notification_center import NOW, _runtime

    center, runtime = _runtime(hass, monkeypatch, native_notify_mobile="")

    async def lookup(*_args):
        if closed:
            center.close()
        else:
            runtime.current.return_value = False
        return "/lovelace/0"

    monkeypatch.setattr(native_notification_link, "link", lookup)
    await center.send(Entry("act", "confirmed", NOW, feature=ROOM), "", False)
    assert not center.view()


@pytest.mark.parametrize("closed", [True, False])
async def test_notification_unload_during_mobile_fallback_stops_other_channels(hass, monkeypatch, closed):
    from custom_components.daikin_cycle_ml.native_notification_center import Entry
    from tests.test_1433_native_notification_center import NOW, SERVICE, _runtime

    center, runtime = _runtime(hass, monkeypatch, native_notify_telegram_event="event.bot",
                               native_notify_telegram_chat="21")

    async def close(*_args):
        if closed:
            center.close()
        else:
            runtime.current.return_value = False

    center.channels.async_send.return_value = False
    hass.services.async_register("notify", SERVICE.removeprefix("notify."), close)
    await center.send(Entry("act", "confirmed", NOW, feature=ROOM), "", False)
    center.channels.async_send.assert_awaited_once()
    assert not center.view()
