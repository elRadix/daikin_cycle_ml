"""Native effect and feedback edge regressions, rounds 221–240."""
from __future__ import annotations

import time
from types import SimpleNamespace as NS

import pytest
from homeassistant.core import Context
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.native_journal import Journal
from custom_components.daikin_cycle_ml.native_liveness import POLLED_S
from custom_components.daikin_cycle_ml.native_provider import Blocked, Provider
from tests.test_1653_trim_self_checked import blueprint, home, real_reload  # noqa: F401


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("fence", ["stop", "defrost", "manual"])
async def test_trim_stop_between_durable_claim_and_dispatch(home, monkeypatch, fence):
    h = await home()
    advance = Journal.advance

    async def stop_after_claim(self, prior, phase, **changes):
        row = await advance(self, prior, phase, **changes)
        if self.entry == h.entry.entry_id and phase == "sending":
            if fence == "stop":
                h.runtime.inhibit = True
            elif fence == "defrost":
                h.set_auto(defrost=True)
                h.show()
            else:
                h.offset += 2
                h.show()
        return row

    monkeypatch.setattr(Journal, "advance", stop_after_claim)
    await h.allow()
    assert not h.writes
    assert not (await h.row()).command


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_trim_ask_expiry_between_durable_claim_and_dispatch(home, monkeypatch):
    h = await home(mode="ask")
    advance = Journal.advance

    async def expire_after_claim(self, prior, phase, **changes):
        row = await advance(self, prior, phase, **changes)
        if self.entry == h.entry.entry_id and phase == "sending":
            h.freezer.tick(31)
            h.show()
        return row

    monkeypatch.setattr(Journal, "advance", expire_after_claim)
    await h.allow()
    assert not h.writes
    assert not (await h.row()).command


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_trim_manual_takeover_between_durable_return_and_dispatch(home, monkeypatch):
    h = await home()
    await h.allow()
    wanted = h.sent()[0]
    await h.later(30, wanted)
    manual = wanted + 2
    advance = Journal.advance

    async def take_over_after_claim(self, prior, phase, **changes):
        row = await advance(self, prior, phase, **changes)
        if self.entry == h.entry.entry_id and phase == "returning":
            h.show(control=manual)
        return row

    monkeypatch.setattr(Journal, "advance", take_over_after_claim)
    await h.do("stop_unattended")
    await h.scan()
    assert h.sent() == [wanted]
    assert float(h.hass.states.get(h.target).state) == manual


@pytest.mark.parametrize("evidence", ["stale", "user", "parent", "retained"])
async def test_trim_budget_cannot_use_untrusted_cloud_quota(hass, freezer, evidence):
    entry = MockConfigEntry(domain="daikin_onecta")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("daikin_onecta", "account")})
    quota = er.async_get(hass).async_get_or_create(
        "sensor", "daikin_onecta", "quota", config_entry=entry,
        device_id=device.id, translation_key="ratelimitremainingday").entity_id
    context = Context(user_id="user") if evidence == "user" else (
        Context(parent_id="automation") if evidence == "parent" else None)
    hass.states.async_set(quota, "100", {"retained": True} if evidence == "retained" else {}, context=context)
    if evidence == "stale":
        freezer.tick(POLLED_S + 1)
    site = object.__new__(Provider)
    site.runtime = NS(tracker=NS(state={"writes": []}))
    site.backend = "onecta"
    site.hass = hass
    site.route = NS(target=NS(config=entry.entry_id), budget=None)
    site.cycle = lambda: NS(attributes={"controls": {"onecta_ratelimit": quota}})
    with pytest.raises(Blocked, match="cloud_limit"):
        site.budget(2)
    hass.states.async_set(quota, "100", force_update=True)
    assert site.budget(2) is None


@pytest.mark.parametrize("bad", [float("nan"), -1., True, 10**400, "1.2"])
def test_peak_limit_requires_valid_measured_house_power(bad):
    from custom_components.daikin_cycle_ml.native_decisions import fits_limit

    day = {"house": {"cap": {"limit_kw": 5.}}}
    assert not fits_limit(day, {"base_load": {"workday": [bad]}}, measured=True)
    assert fits_limit(day, {"base_load": {"workday": [1.2]}}, measured=True)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), True, -1., 10**400, "5.0"])
def test_peak_limit_rejects_malformed_cap(bad):
    from custom_components.daikin_cycle_ml.native_decisions import fits_limit

    assert not fits_limit({"house": {"cap": {"limit_kw": bad}}},
                          {"base_load": {"workday": [1.2]}}, measured=True)


@pytest.mark.parametrize("window", [{"start": 10.}, {"start": 10., "end": float("inf")},
                                   {"start": 20., "end": 10.}, {"start": 10**400, "end": 20.}, {"start": 1e100, "end": 1e101}, ["bad"]])
def test_native_action_log_keeps_measurements_without_valid_window(window):
    from custom_components.daikin_cycle_ml.native_action_log import actions
    from custom_components.daikin_cycle_ml.native_profiles import PRICE
    from tests.test_1584_function_logbook import _change

    auto = {"room_c": 21., "price_shift": {"window": window}}
    result = actions({PRICE: _change(2., 0.)}, {}, {}, auto)[PRICE]
    assert result["facts"]["room_c"] == 21.
    assert "window" not in result["facts"]


@pytest.mark.parametrize("window", [{"start": 10.}, {"start": 10., "end": float("inf")},
                                   {"start": 20., "end": 10.}, {"start": 10**400, "end": 20.}, ["bad"]])
async def test_partial_or_invalid_price_window_is_not_an_opportunity(hass, window):
    from custom_components.daikin_cycle_ml.native_planning import opportunities
    from tests.test_1086_nc4_plan import HEAT

    hass.states.async_set("sensor.hp", "on", {"controls": {"onecta": {"lwt_offset": "number.hp_offset"}},
        "automation": {"price_shift": {"want": "preheat", "window": window}}})
    er.async_get(hass).async_get_or_create("number", "daikin_onecta", "hp_offset",
                                          suggested_object_id="hp_offset")
    hass.states.async_set("number.hp_offset", "0", {"min": -5, "max": 5})
    result = opportunities(hass, {}, hass.states.get("sensor.hp"), (HEAT,),
                           battery_clear=True, solar_clear=True, price_clear=True)
    assert not result


@pytest.mark.parametrize("stage", ["trim", "fleet"])
async def test_old_runtime_cannot_publish_after_rescue_unload(hass, monkeypatch, stage):
    from unittest.mock import AsyncMock, Mock

    from custom_components.daikin_cycle_ml.control import ControlTracker
    from custom_components.daikin_cycle_ml import native_runtime as module

    entry = MockConfigEntry(domain="daikin_cycle_ml", options={"native_notifications_enabled": True})
    entry.add_to_hass(hass)
    tracker = ControlTracker(hass, NS(day_plan={}), entry.entry_id)
    runtime = module.NativeRuntime(hass, entry, tracker)
    tracker.native = runtime
    monkeypatch.setattr(runtime, "current", lambda: not runtime.stopped)
    monkeypatch.setattr(runtime, "scan", AsyncMock(return_value={"mode": "act", "phase": "held", "functions": {}}))
    monkeypatch.setattr(runtime.notifications, "load", AsyncMock())
    delivered = AsyncMock()
    monkeypatch.setattr(runtime.notifications, "refresh", delivered)
    notice = Mock()
    monkeypatch.setattr(module.native_notice, "report", notice)

    async def unload(*_args):
        runtime.stop()
        return False

    trim = AsyncMock(side_effect=unload if stage == "trim" else None, return_value=False)
    fleet = AsyncMock(side_effect=unload if stage == "fleet" else None, return_value=False)
    monkeypatch.setattr(module.native_trim_self, "rescue", trim)
    monkeypatch.setattr(module.native_self_check, "rescue", fleet)
    runtime.dirty = True
    await runtime.refresh()
    assert runtime.status["phase"] == "starting"
    notice.assert_not_called()
    delivered.assert_not_awaited()
    assert fleet.await_count == (0 if stage == "trim" else 1)


async def test_trim_rescue_retries_when_journal_unavailable(hass):
    import sqlite3
    from unittest.mock import AsyncMock

    from custom_components.daikin_cycle_ml.native_trim_self import rescue

    journal = NS(read=AsyncMock(side_effect=[sqlite3.OperationalError("database is locked"), None]))
    runtime = NS(trim_checked=0., journal=journal, hass=hass)
    assert not await rescue(runtime)
    assert runtime.trim_checked == 0.
    assert not await rescue(runtime)
    assert journal.read.await_count == 2 and runtime.trim_checked > 0.


def test_malformed_solar_window_does_not_remove_other_log_facts():
    from custom_components.daikin_cycle_ml.native_action_log import actions
    from custom_components.daikin_cycle_ml.native_profiles import SUN
    from tests.test_1584_function_logbook import _change

    auto = {"room_c": 21., "solar_boost": {"soc": 80, "boost": ["bad"]}}
    result = actions({SUN: _change(2., 0.)}, {}, {}, auto)[SUN]["facts"]
    assert result["room_c"] == 21. and result["battery_pct"] == 80
    assert "window" not in result and "use_kwh" not in result
