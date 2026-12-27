"""Entry-local integration of proposal, display log and non-blocking delivery."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.daikin_cycle_ml.native_notification_center import (
    Entry,
    NotificationCenter,
    Settings,
    _plan_slots,
    _reading,
)
from custom_components.daikin_cycle_ml.native_notification_channels import ChannelAction
from custom_components.daikin_cycle_ml.native_notification_setup import async_schema, async_validate

ENTRY = "first-pump"
USER = "admin-for-first-pump"
NOW = 1_798_000_000.0
SERVICE = "notify.mobile_app_phone"
FUNCTION = "smart_hot_water"


def _runtime(hass, monkeypatch, **options):
    from custom_components.daikin_cycle_ml import native_notification_center as module

    monkeypatch.setattr(module, "time", SimpleNamespace(time=lambda: NOW))
    entry = MagicMock(entry_id=ENTRY, title="EPRA12EAV3")
    entry.options = {"native_notifications_enabled": True, "native_notify_admin": USER,
                     "native_notify_mobile": SERVICE, **options}
    runtime = MagicMock(hass=hass, entry=entry, lock=asyncio.Lock())
    runtime.current.return_value = True
    runtime.live.notification_intents.return_value = ()
    runtime.live.notification_outcomes.return_value = ()
    center = NotificationCenter(runtime)
    center.store = MagicMock(async_load=AsyncMock(return_value={}))
    center.channels = MagicMock(async_send=AsyncMock(return_value=True), async_replace=AsyncMock(return_value=True))
    center.emit = MagicMock(wraps=center.emit)
    def collect(_hass, coro, _name):
        # Unit tests drive transport explicitly; don't launch background tasks.
        coro.close()
    entry.async_create_background_task.side_effect = collect
    return center, runtime


def test_settings_are_opt_in_and_disallow_external_approval_link():
    assert not Settings.read({}).enabled
    assert Settings.read({"native_notify_path": "//example.org"}).path == "/lovelace/0"
    assert Settings.read({"native_notify_path": "/dashboard/heating", "native_notify_modes": ["ask", {}, "bad"],
                          "native_notify_telegram_chat": "1234"}).modes == {"ask"}
    for query in ("", True, "-1234", "1.5", "٠١"):
        assert Settings.read({"native_notify_telegram_chat": query}).telegram_chat is None
    assert Settings.read({"native_notify_telegram_chat": 51}).telegram_chat == 51
    assert _reading("off") is False
    assert _reading("on") is True
    assert _reading(True) is True
    assert _reading(1.0) == 1
    assert _reading(float("inf")) is None
    assert _reading("arbitrary") is None


async def test_setup_validates_destinations_and_defaults_to_no_actions(hass):
    schema = await async_schema(hass, {})
    assert schema({})["native_notifications_enabled"] is False
    for extra, error in [
        ({"native_notify_path": "//example.org"}, "nco_invalid_path"),
        ({"native_notify_target": "light.living"}, "nco_invalid_target"),
        ({"native_notify_admin": "no-such-admin"}, "nco_invalid_admin"),
        ({"native_notify_mobile_entry": "no-such-app"}, "nco_invalid_mobile"),
        ({"native_notify_mobile": "notify.some_group"}, "nco_invalid_mobile"),
        ({"native_notify_telegram_chat": "-123"}, "nco_invalid_telegram"),
    ]:
        _, actual = await async_validate(hass, {"native_notifications_enabled": True, **extra})
        assert actual == error
    saved, error = await async_validate(hass, {"native_notify_target": "notify.private_chat"})
    assert error is None and not saved["native_notifications_enabled"]
    assert saved["native_notify_telegram_entry"] == ""


async def test_log_tracks_delivery_without_duplicate_status_or_tokens(hass, monkeypatch):
    center, runtime = _runtime(hass, monkeypatch)
    await center.load()
    await center.load()
    center.store.async_load.assert_awaited_once()
    intent = SimpleNamespace(ticket="never-serialize-this", expires=NOW + 1800, feature=FUNCTION,
                             returning=False, change=SimpleNamespace(entity="switch.water", before="off", after="on", attribute="x"))
    runtime.live.notification_intents.return_value = (intent,)
    center.observe({}, {}, NOW)
    center.observe({}, {}, NOW)
    assert len(center.view()) == 1
    item, key = center.emit.call_args.args
    assert item.current is False and item.proposed is True
    await center.send(item, key, False)
    assert len(center.view()) == 1
    assert center.view()[0]["channels"] == {"mobile": "sent"}
    assert "never-serialize-this" not in repr(center.view())
    assert center.channels.async_send.await_args.args[1].title.startswith("Daikin Cycle ML —")
    assert center.channels.async_send.await_args.args[1].eligible
    center.close()
    assert center.closed and not center.pending
    center.channels.close.assert_called_once()


@pytest.mark.parametrize("decision", ["approved", "declined", "blocked"])
async def test_callbacks_correlate_once_and_keep_command_unsent(hass, monkeypatch, decision):
    center, rt = _runtime(hass, monkeypatch)
    center.pending["intent"] = Entry("ask", "pending", NOW, feature=FUNCTION, deadline=NOW + 1800)
    rt.live.notification_answer.return_value = {"status": decision, "reason": "hot_water_priority"}
    result = await center.answer(ChannelAction("intent", True, "not-the-admin", "telegram"))
    assert "Daikin Cycle ML" in result
    rt.live.notification_answer.assert_not_called()
    assert center.view()[0]["status"] == "unauthorized"
    result = await center.answer(ChannelAction("intent", True, USER, "mobile_app"))
    assert "Daikin Cycle ML" in result
    rt.live.notification_answer.assert_called_once_with(FUNCTION, "intent", True)
    assert center.view()[0]["status"] == decision
    assert center.view()[0].get("command") == (None if decision == "approved" else "not_sent")
    assert rt.schedule.call_count == (1 if decision in {"approved", "declined"} else 0)
    await center.answer(ChannelAction("intent", True, USER, "telegram"))
    assert center.view()[0]["status"] == "already_handled"
    assert rt.live.notification_answer.call_count == 1


async def test_a_moving_plan_does_not_push_a_real_action_out_of_the_logbook(hass, monkeypatch):
    """27 December: 31 of the 40 lines were plan changes since 04:32, and the night's actions were gone."""
    center, _ = _runtime(hass, monkeypatch)
    center.record(Entry("act", "confirmed", NOW, feature=FUNCTION, action="heating_off", command="confirmed"))
    for n in range(1, 60):
        center.record(Entry("plan", "rescheduled", NOW + n, feature="solar_boost", start=NOW + 60 * n, command="not_sent"))
    rows = center.view()
    assert rows[-1]["action"] == "heating_off" and len(rows) == 21 and rows[0]["ts"] == NOW + 59


async def test_nco_planning_and_readback_states_remain_separate(hass, monkeypatch):
    center, _ = _runtime(hass, monkeypatch)
    advised = {"requested_modes": {FUNCTION: "advise"}, "native_advice": {"decisions": {FUNCTION: "review_boost"}}}
    day = {"ts": NOW, "actions": [{"kind": "dhw_reheat", "start": NOW + 7200, "end": NOW + 10800}]}
    center.observe(advised, day, NOW)
    assert [(r["mode"], r["status"]) for r in center.view()] == [("plan", "proposed"), ("advise", "new")]
    day["actions"][0]["start"] += 1800
    center.observe(advised, day, NOW + 5)
    assert center.view()[0]["status"] == "rescheduled"
    assert center.view()[0]["prior_start"] == NOW + 7200
    mode = {"requested_modes": {FUNCTION: "act"}}
    for actual, expected, command in [
        ("sending", "sent", "sent"), ("waiting_readback", "waiting_readback", "sent"),
        ("confirmed", "confirmed", "confirmed"), ("returning", "return_pending", "sent"),
        ("readback_timeout", "uncertain", "uncertain"), ("confirmed", "return_confirmed", "confirmed"),
    ]:
        center.observe(dict(mode, functions={FUNCTION: actual}), day, NOW + 6)
        assert center.view()[0]["status"] == expected
        assert center.view()[0]["command"] == command
    center.observe(mode, {"ts": NOW, "actions": []}, NOW + 60)
    assert center.view()[0]["status"] == "return_confirmed"         # one empty plan cancels nothing
    center.observe(mode, {"ts": NOW, "actions": []}, NOW + 361)
    assert center.view()[0]["status"] == "return_confirmed"         # however long it stands (#1608)
    center.observe(mode, {"ts": NOW + 361, "actions": []}, NOW + 362)
    assert center.view()[0]["status"] == "cancelled"
    assert center.view()[0]["source"] == "proposal"


def test_invalid_and_past_plans_cannot_trigger_notification():
    assert not _plan_slots({"ts": NOW - 2000, "actions": []}, NOW)
    assert not _plan_slots({"ts": NOW, "actions": [
        {"kind": "preheat", "start": NOW - 40, "end": NOW},
        {"kind": "unknown", "start": NOW, "end": NOW + 50},
    ]}, NOW)


async def test_quiet_hours_and_unlinked_notifications_fall_back_locally(hass, monkeypatch):
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.daikin_cycle_ml import native_notification_center as module

    local_create = MagicMock()
    monkeypatch.setattr(module.persistent_notification, "async_create", local_create)
    center, runtime = _runtime(hass, monkeypatch, native_notify_modes=["ask"],
                               native_notify_telegram_event="event.bot", native_notify_telegram_chat="21",
                               native_notify_target="notify.extra")
    center.emit(Entry("advise", "new", NOW))
    runtime.entry.async_create_background_task.assert_not_called()
    runtime.current.return_value = False
    await center.send(Entry("ask", "pending", NOW), "key", False)
    center.channels.async_send.assert_not_awaited()
    runtime.current.return_value = True
    monkeypatch.setattr(module, "_quiet_now", lambda *args, **kwargs: True)
    quiet = Entry("plan", "proposed", NOW)
    await center.send(quiet, "", False)
    assert quiet.channels == {"quiet_hours": "suppressed"}

    mobile_reports = []
    async def mobile(call):
        mobile_reports.append(call.data)
        if len(mobile_reports) == 1:
            raise HomeAssistantError("test rejection")
    hass.services.async_register("notify", "mobile_app_phone", mobile)
    center.channels.async_replace.return_value = False
    fallback = AsyncMock(side_effect=[False, True])
    monkeypatch.setattr(module, "async_send_notification", fallback)
    first = Entry("ask", "declined", NOW)
    await center.send(first, "one", True)
    assert first.channels == {"mobile": "failed", "telegram": "failed", "notify": "failed", "home_assistant": "sent"}
    local_create.assert_called_once()
    second = Entry("off", "stopped", NOW)
    await center.send(second, "", True)
    assert second.channels == {"mobile": "sent", "telegram": "failed", "notify": "sent"}
    assert "actions" not in mobile_reports[-1]["data"]
    assert mobile_reports[-1]["data"]["url"] == f"/lovelace/0?dcm_tab=advice&dcm_at={int(NOW)}"

    other, _ = _runtime(hass, monkeypatch, native_notify_mobile="")
    await other.send(Entry("act", "confirmed", NOW), "", False)
    assert local_create.call_count == 2

    async def race(*_args):
        center.close()
        return True
    center.channels.async_send.side_effect = race
    await center.send(Entry("ask", "sent", NOW), "old", False)
    assert center.closed


async def test_approval_expires_or_becomes_invalid_and_updates_existing_alert(hass, monkeypatch):
    from custom_components.daikin_cycle_ml.native_provider import Blocked

    center, rt = _runtime(hass, monkeypatch)
    center.pending["expired"] = Entry("ask", "pending", NOW-1800, feature=FUNCTION, deadline=NOW)
    await center.answer(ChannelAction("expired", True, USER, "telegram"))
    assert center.view()[0]["status"] == "expired"
    assert center.emit.call_args.kwargs == {"replace_card": True}
    rt.live.notification_answer.assert_not_called()
    center.pending["missing"] = Entry("ask", "pending", NOW, deadline=NOW+1800)
    await center.answer(ChannelAction("missing", True, USER, "telegram"))
    assert center.view()[0]["reason"] == "no_current_proposal"

    center.pending["bad"] = Entry("ask", "pending", NOW, feature=FUNCTION, deadline=NOW+1800)
    rt.live.notification_answer.side_effect = Blocked("hot_water_priority")
    assert "hot water" in (await center.answer(ChannelAction("bad", True, USER, "telegram"))).lower()
    assert center.view()[0]["command"] == "not_sent"
    rt.schedule.assert_not_called()
    await center.answer(ChannelAction("unknown", True, USER, "mobile_app"))
    assert center.view()[0]["status"] == "superseded"
    center.close()
    await center.answer(ChannelAction("unknown", True, USER, "mobile_app"))
    assert center.view()[0]["status"] == "superseded"  # don't append after unloading


def test_runtime_supersedes_proposals_and_reports_dispatch_refusal(hass, monkeypatch):
    center, rt = _runtime(hass, monkeypatch)
    prev = Entry("ask", "pending", NOW, feature=FUNCTION, deadline=NOW + 100)
    center.pending.update({"old": prev, "expired": Entry("ask", "pending", NOW - 100, deadline=NOW)})
    center.used["refused"] = "approved"
    rt.live.notification_outcomes.return_value = [
        SimpleNamespace(ticket="old", status="returning", returning=True, reason="", feature=FUNCTION),
        SimpleNamespace(ticket="refused", status="blocked", returning=True, reason="hot_water_priority", feature=FUNCTION),
    ]
    rt.live.notification_intents.return_value = [SimpleNamespace(
        ticket="return", expires=NOW + 30, feature=FUNCTION, returning=True,
        change=SimpleNamespace(entity="number.tank", before=50, after=52),
    )]
    hass.states.async_set("number.tank", "52", {"unit_of_measurement": "°C"})
    center.observe({}, {}, NOW)
    assert [r["status"] for r in center.view()] == ["pending", "not_executed", "expired", "approved"]
    assert center.pending["return"].current == 52 and center.pending["return"].proposed == 50
    assert center.pending["return"].unit == "°C"
    assert center.pending["return"].stage == "return"
    center.observe({}, {}, NOW)
    assert len(center.view()) == 4


def test_supervised_notification_never_transports_its_commissioning_ticket(hass, monkeypatch):
    center, _ = _runtime(hass, monkeypatch)
    for phase, configured, state, expected in [
        ("shadow", "ask", "ready", "proposed"),
        ("held", "ask", "verified", "confirmed"),
        ("restored", "ask", "monitoring", "return_confirmed"),
        ("recovery_required", "act", "blocked", "return_failed"),
        ("held", "act", "verified", "confirmed"),
        ("restored", "act", "monitoring", "return_confirmed"),
    ]:
        snapshot = {"phase": phase, "commissioning": {
            "configured": configured, "state": state, "ticket": "never-share", "baseline": 20,
            "requested": 21, "unit": "°C",
        }}
        center.observe(snapshot, {}, NOW)
        center.observe(snapshot, {}, NOW)
        assert center.view()[0]["status"] == expected
        assert "never-share" not in repr(center.view())
        assert not center.pending
    center.observe({"phase": "active"}, {}, NOW)
    center.observe({"phase": "restored"}, {}, NOW)
    assert center.view()[0]["mode"] == "off"


def test_repeated_outcomes_short_plan_changes_and_stale_plan_are_not_spam(hass, monkeypatch):
    center, _ = _runtime(hass, monkeypatch)
    plan = {"ts": NOW, "actions": [{"kind": "solar_boost", "start": NOW - 40, "end": NOW + 1500}]}
    state = {"functions": {FUNCTION: "forecast_conflict"}, "requested_modes": {FUNCTION: "act"}}
    center.observe(state, plan, NOW)
    assert [r["status"] for r in center.view()] == ["proposed", "blocked"]
    plan["actions"][0]["start"] += 30
    center.observe(state, plan, NOW + 30)
    assert len(center.view()) == 2
    center.observe({"functions": {FUNCTION: "sending", "solar_boost": "idle"}}, {}, NOW + 31)
    assert center.view()[0]["status"] == "deferred"
    center.observe(state, {}, NOW + 32)
    assert center.view()[0]["status"] == "blocked"


async def test_verified_daikin_schedule_is_separate_and_only_read_when_fresh(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import plan_builder

    center, rt = _runtime(hass, monkeypatch)
    rt.tracker.coordinator.dhw_usage = {}
    read = MagicMock(return_value={"native_reheats": [NOW-1, NOW+100]})
    monkeypatch.setattr(plan_builder, "dhw_inputs", read)
    day = {"start": NOW - 1200, "outlook": {"start": NOW + 24*3600}}
    center.observe_schedule(day, NOW)
    read.assert_not_called()
    rt.tracker.coordinator.dhw_usage = {"schedule": {"ts": NOW, "source": "runs"}}
    center.observe_schedule(day, NOW)
    read.assert_not_called()
    rt.tracker.coordinator.dhw_usage["schedule"]["source"] = "schedule"
    await center.refresh({}, day)
    one = center.view()[0]
    assert (one["source"], one["status"], one["start"]) == ("daikin", "scheduled", NOW+100)
    assert "end" not in one
    await center.refresh({}, day)
    assert len(center.view()) == 1
    read.return_value = {"native_reheats": [NOW + 100, NOW + 200]}
    await center.refresh({}, day)
    assert len(center.view()) == 2  # existing native item was not repeated
    rt.current.return_value = False
    await center.refresh({}, day)
    center.close()
    await center.refresh({}, day)
    other, _ = _runtime(hass, monkeypatch, native_notify_modes=["act"])
    other.observe_schedule(day, NOW)
    other.store.async_load.side_effect = OSError("read failure")
    await other.refresh({}, day)
    assert not other.view()


async def test_valid_mobile_and_telegram_pairing_setup_selectors(hass, hass_admin_user, entity_registry):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    app = MockConfigEntry(domain="mobile_app", title="Phone")
    bot = MockConfigEntry(domain="telegram_bot", title="Bot")
    app.add_to_hass(hass)
    bot.add_to_hass(hass)
    entity = entity_registry.async_get_or_create("event", "telegram_bot", "bot-id", config_entry=bot)
    raw = {"native_notifications_enabled": True, "native_notify_admin": hass_admin_user.id,
           "native_notify_mobile": SERVICE, "native_notify_mobile_entry": app.entry_id,
           "native_notify_telegram_event": entity.entity_id, "native_notify_telegram_chat": "42"}
    config, error = await async_validate(hass, raw)
    assert error is None
    assert config["native_notify_telegram_entry"] == bot.entry_id
    await async_schema(hass, config)
    config, error = await async_validate(hass, dict(raw, native_notify_mobile_entry=bot.entry_id))
    assert error == "nco_invalid_mobile"
    config, error = await async_validate(hass, dict(raw, native_notify_telegram_chat="-42"))
    assert error == "nco_invalid_telegram"


async def test_delivery_only_target_is_waited_on_and_stop_blocks_later_sends(hass, monkeypatch):
    from homeassistant.exceptions import HomeAssistantError
    from custom_components.daikin_cycle_ml import native_notification_center as module

    calls = []
    async def handler(call):
        calls.append(call.data["message"])
        if call.data["message"] == "failed":
            raise HomeAssistantError("test")
    hass.services.async_register("notify", "fallback", handler)
    hass.services.async_register("notify", "send_message", handler)
    hass.states.async_set("notify.existing", "unknown")
    assert await module.async_send_notification(hass, "notify.existing", "entity")
    assert await module.async_send_notification(hass, "notify.fallback", "legacy")
    assert not await module.async_send_notification(hass, "notify.fallback", "failed")
    assert not await module.async_send_notification(hass, "notify.unregistered", "nothing")
    assert calls == ["entity", "legacy", "failed"]

    center, _ = _runtime(hass, monkeypatch, native_notify_mobile="", native_notify_telegram_event="event.bot",
                         native_notify_telegram_chat="21", native_notify_target="notify.extra")
    async def close(*_args):
        center.close()
        return True
    center.channels.async_replace.side_effect = close
    await center.send(Entry("ask", "declined", NOW), "request", True)
    assert center.closed
    center.channels.async_replace.assert_awaited_once()

    other, _ = _runtime(hass, monkeypatch, native_notify_mobile="", native_notify_target="notify.extra")
    async def close_generic(*_args):
        other.close()
        return True
    monkeypatch.setattr(module, "async_send_notification", close_generic)
    await other.send(Entry("plan", "rescheduled", NOW), "", False)
    assert not other.view()


async def test_options_flow_rejects_bad_path_and_saves_explicit_opt_in(hass):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow

    entry = MockConfigEntry(domain="daikin_cycle_ml", title="Pump")
    entry.add_to_hass(hass)
    flow = DaikinCycleMLOptionsFlow()
    flow.hass = hass
    flow.handler = entry.entry_id
    flow._config_entry = entry
    menu = await flow.async_step_notifications()
    assert "notifications_native" in menu["menu_options"]
    form = await flow.async_step_notifications_native()
    assert form["step_id"] == "notifications_native"
    invalid = await flow.async_step_notifications_native({"native_notify_path": "https://example.net"})
    assert invalid["errors"] == {"base": "nco_invalid_path"}
    result = await flow.async_step_notifications_native({"native_notifications_enabled": True, "native_notify_modes": ["ask"]})
    assert result["data"]["native_notifications_enabled"] is True
    assert result["data"]["native_notify_modes"] == ["ask"]


@pytest.mark.parametrize("plan", [None, {"ts": NOW, "actions": []}])
async def test_real_runtime_publishes_entry_scoped_log_after_scan(hass, monkeypatch, plan):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.daikin_cycle_ml.control import ControlTracker
    from custom_components.daikin_cycle_ml.native_runtime import NativeRuntime

    entry = MockConfigEntry(domain="daikin_cycle_ml", options={"native_notifications_enabled": True})
    entry.add_to_hass(hass)
    tracker = ControlTracker(hass, SimpleNamespace(day_plan=plan), entry.entry_id)
    runtime = NativeRuntime(hass, entry, tracker)
    tracker.native = runtime
    monkeypatch.setattr(runtime, "current", lambda: True)
    state = {"mode": "off", "phase": "active", "functions": {}}
    monkeypatch.setattr(runtime, "scan", AsyncMock(return_value=state))
    delivered = AsyncMock()
    monkeypatch.setattr(runtime.notifications, "refresh", delivered)
    runtime.dirty = True
    await runtime.refresh()
    delivered.assert_awaited_once_with(state, plan or {})
    assert "notification_log" not in tracker.summary()
    runtime.notifications.record(Entry("ask", "declined", NOW, feature=FUNCTION))
    visible = tracker.summary()["notification_log"]
    assert visible == [{"mode": "ask", "status": "declined", "ts": NOW, "feature": FUNCTION, "channels": {}}]
    assert "_audit" not in repr(visible)
    runtime.stop()


async def test_runtime_retries_unread_notification_store_before_control(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import native_runtime as module
    from custom_components.daikin_cycle_ml.native_profiles import ROOM

    center, runtime = _runtime(hass, monkeypatch)
    runtime.notifications = center
    runtime.dirty = True
    runtime.status = {"mode": "off", "phase": "starting"}
    runtime.tracker.coordinator.day_plan = {}
    runtime.scan = AsyncMock(return_value={"mode": "off", "phase": "restored", "functions": {}})
    saved_log = Entry("act", "paused", NOW - 60, feature=ROOM).public()
    saved = {"history": [saved_log], "seen": {"paused": {ROOM: NOW + 7200}}}
    center.store.async_load.side_effect = [OSError("first read failed"), OSError("still unavailable"), saved]
    monkeypatch.setattr(module.native_trim_self, "rescue", AsyncMock(return_value=False))
    monkeypatch.setattr(module.native_self_check, "rescue", AsyncMock(return_value=False))
    monkeypatch.setattr(module.native_notice, "report", MagicMock(return_value="unclaimed"))
    await module.NativeRuntime.refresh(runtime)
    runtime.scan.assert_not_awaited()
    assert runtime.status["phase"] == "recovery_required"
    center.store.async_delay_save.assert_not_called()
    assert not center.init_done
    # The next scan may proceed only after the actual saved pause and history
    # have both been read, rather than treating an unread store as empty.
    async def scan():
        assert center.pauses.active(NOW) == {ROOM: NOW + 7200}
        assert center.log == [saved_log]
        return {"mode": "off", "phase": "restored", "functions": {}}
    runtime.scan.side_effect = scan
    runtime.dirty = True
    await module.NativeRuntime.refresh(runtime)
    runtime.scan.assert_awaited_once()
    assert center.store.async_load.await_count == 3
    assert center.init_done and runtime.status["phase"] == "restored"
