"""#1602: a short database lock, own commands, the order of actions and permissions of half an hour.

Live install, 24 December 2026: another writer held the database for a moment, the answer
to "heating off" was missed, and the next "heating on" showed the room of the stop before it.
"""
from __future__ import annotations

import sqlite3
import time
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.daikin_cycle_ml import native_action_log as action_log
from custom_components.daikin_cycle_ml import native_enrollment, native_fleet, native_notification_center as nc, native_runtime
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from custom_components.daikin_cycle_ml.native_actions import Change
from custom_components.daikin_cycle_ml.native_journal import CONSENT_S
from custom_components.daikin_cycle_ml.native_live import Live
from custom_components.daikin_cycle_ml.native_profiles import HOT, ROOM
from custom_components.daikin_cycle_ml.native_provider import Blocked
from tests.test_1086_live_provider import blueprint, real_reload  # noqa: F401
from tests.test_1086_nc1_trim_shadow import prepare
from tests.test_1433_native_notification_center import NOW, _runtime

CLIMATE = "climate.fixture_offset"
CHANGE = Change(CLIMATE, "heat", "off", "climate.set_hvac_mode", "hvac_mode")
MODES = {"requested_modes": {ROOM: "act"}}


def busy():
    error = sqlite3.OperationalError("database is locked")
    error.sqlite_errorcode = sqlite3.SQLITE_BUSY
    return error


@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("inner", [False, True])
async def test_a_short_lock_does_not_take_the_functions_out(hass, tmp_path, monkeypatch, caplog, inner):
    entry, _, _ = await prepare(hass, tmp_path)
    runtime = entry.runtime_data.control.native
    try:
        await hass.async_block_till_done(wait_background_tasks=True)
        monkeypatch.setattr(native_runtime, "LOCK_RETRY_S", 0)
        if inner:
            real, failed = runtime.live.review, []

            def review(*args, **kw):
                if not failed:
                    failed.append(1)
                    raise busy()
                return real(*args, **kw)
            monkeypatch.setattr(runtime.live, "review", review)
        else:
            scan = AsyncMock(side_effect=[busy(), dict(runtime.status, functions={ROOM: "idle"})])
            monkeypatch.setattr(runtime, "scan", scan)
        caplog.clear()
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert runtime.status["phase"] != "recovery_required" and "functions" in runtime.status
        assert "paused for recovery" not in caplog.text
        if inner:
            assert failed and runtime.status["settings_status"] != "recovery"
            # Anything else keeps the return paths, and the log says what it was.
            monkeypatch.setattr(runtime.live, "review", MagicMock(side_effect=KeyError("private detail")))
            for _ in range(2):
                runtime.schedule()
                await hass.async_block_till_done(wait_background_tasks=True)
            assert runtime.status["settings_status"] == "recovery"
            assert caplog.text.count("Native settings paused for recovery (KeyError)") == 1
            assert "private detail" not in caplog.text
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(("error", "expected"), [
    (busy(), True), (sqlite3.OperationalError("no code"), False), (sqlite3.DatabaseError("x"), False), (OSError(), False)])
def test_only_a_lock_is_tried_again(error, expected):
    assert native_runtime.locked(error) is expected


def _said(center, wanted, before, *, returning, facts, confirmed=None):
    sent = {ROOM: {"steps": [{"wanted": wanted, "before": before}], "sent": NOW, "returning": returning,
                   "confirmed_at": confirmed}}
    done = {ROOM: {"state": "confirmed" if confirmed else "waiting", "by": "espaltherma", "seconds": 60}}
    center.actions = action_log.actions(sent, done, {ROOM: "onecta"})
    center.actions[ROOM]["facts"] = facts


async def test_a_missed_answer_does_not_lend_its_measurements_to_the_next_action(hass, monkeypatch):
    center, _ = _runtime(hass, monkeypatch)
    warm = {"room_c": 21.9, "room_target_c": 21.5, "outdoor_c": 11.0}
    cold = {"room_c": 21.1, "room_target_c": 21.5, "outdoor_c": 10.9}
    _said(center, "off", "heat", returning=False, facts=warm)
    center.observe({**MODES, "functions": {ROOM: "sending"}}, {}, NOW)
    # A locked scan in between: the answer is only seen once the stop is being held.
    _said(center, "off", "heat", returning=False, facts=warm, confirmed=NOW + 60)
    center.observe({**MODES, "functions": {ROOM: "holding"}}, {}, NOW + 90)
    stop, = center.view()
    assert (stop["status"], stop["action"], stop["facts"]["room_c"], stop["reason"]) == (
        "confirmed", "heating_off", 21.9, "room_warm")
    center.entry.async_create_background_task.assert_called_once()        # and it is announced
    _said(center, "off", "heat", returning=True, facts=cold)
    center.observe({**MODES, "functions": {ROOM: "returning"}}, {}, NOW + 2700)
    center.actions = {}
    center.observe({**MODES, "functions": {ROOM: "confirmed"}}, {}, NOW + 2760)
    start = center.view()[0]
    assert (start["status"], start["action"], start["facts"]["room_c"], start["reason"]) == (
        "return_confirmed", "heating_on", 21.1, "room_cold")


async def test_actions_are_in_order_and_a_restart_cancels_no_plan(hass, monkeypatch):
    center, _ = _runtime(hass, monkeypatch)
    day = {"ts": NOW, "actions": [{"kind": "dhw_reheat", "start": NOW + 7200, "end": NOW + 10800}]}
    center.observe(MODES, day, NOW)
    empty = {"ts": NOW, "actions": []}
    center.observe(MODES, empty, NOW + 10)
    center.observe(MODES, day, NOW + 40)
    center.observe(MODES, empty, NOW + 400)
    assert [row["status"] for row in center.view()] == ["proposed"]
    center.observe(MODES, empty, NOW + 710)
    assert [row["status"] for row in center.view()] == ["proposed"]       # the same plan again proves nothing (#1608)
    center.observe(MODES, {**empty, "ts": NOW + 710}, NOW + 711)
    assert [row["status"] for row in center.view()] == ["cancelled", "proposed"]
    assert center.view()[0]["feature"] == HOT and not center.missing
    # A run whose time has passed without one reading of the heat pump is told as unknown, not left out (#2049).
    center.plan = {"dhw_reheat": (NOW, NOW + 720)}
    center.observe(MODES, empty, NOW + 730)
    assert [row["status"] for row in center.view()] == ["unknown", "cancelled", "proposed"] and not center.plan
    # Found late, still in its own place.
    center.log.append({**center.log[0], "ts": NOW - 500, "status": "late"})
    assert [row["ts"] for row in center.view()] == sorted((row["ts"] for row in center.view()), reverse=True)


async def test_the_command_of_dcm_itself_is_not_someone_elses(hass):
    from custom_components.daikin_cycle_ml.control import ControlTracker

    tracker = ControlTracker.__new__(ControlTracker)
    tracker.state = {}
    hass.services.async_register("climate", "set_hvac_mode", lambda call: None)
    port = native_fleet.Services(hass, MagicMock(), MagicMock(), MagicMock(),
                                 announce=native_fleet.announcer(NS(tracker=tracker)))
    await port.send(*CHANGE.service(False))
    now = time.time()
    own = {"ts": now + 63, "entity": CLIMATE, "old": "heat/None", "new": "off/None"}
    assert ct._reported(tracker.state, own)
    assert not ct._reported(tracker.state, {**own, "new": "heat/None", "old": "off/None"})
    assert not ct._reported(tracker.state, {**own, "ts": now + ct.OWN_S + 60})
    assert not ct._reported(tracker.state, {**own, "entity": "climate.other"})
    tracker.own_call("button.press", {"entity_id": "button.fixture"})
    assert tracker.state["own"][-1]["new"] == "press"
    ct.record_own(tracker.state, now + 2 * ct.OWN_S, CLIMATE, "heat")
    assert len(tracker.state["own"]) == 1
    assert native_fleet.announcer(NS()) is None


@pytest.mark.parametrize("returning", [False, True])
def test_a_request_waits_half_an_hour_and_then_lapses(freezer, returning):
    live = Live()
    live.offer(ROOM, "same", CHANGE, returning)
    ticket = live.offers[ROOM].ticket
    freezer.tick(CONSENT_S - 1)
    live.offer(ROOM, "same", CHANGE, returning)
    answer = {"feature": ROOM, "ticket": ticket}
    assert live.answer({**answer, "action": "function_status"})["ticket"] == ticket
    freezer.tick(1)
    with pytest.raises(Blocked, match="no_current_proposal"):
        live.answer({**answer, "action": "function_approve"})


def test_an_authorization_waits_half_an_hour_and_then_lapses(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(native_enrollment, "time", NS(monotonic=lambda: clock[0]))
    review = dict(ticket="t", revision=1, until=clock[0] + CONSENT_S, binding="b", targets=())
    runtime = NS(function_reviews={ROOM: review}, current=lambda: True, transfer=None, function_ports={},
                 live=NS(adapters={}, routes={}), enrolled=set())
    msg = dict(feature=ROOM, ticket="t", revision=1)
    clock[0] += 1799
    assert native_enrollment.grant(runtime, msg, "admin")["binding"] == "b"
    clock[0] += 1
    with pytest.raises(Blocked, match="stale_proposal"):
        native_enrollment.grant(runtime, msg, "admin")


async def test_every_request_and_its_answer_are_in_the_logbook(hass, monkeypatch):
    """#1604: also with messages off, and also when the answer is given in Planner. One request is one line."""
    center, runtime = _runtime(hass, monkeypatch, native_notifications_enabled=False)
    live = runtime.live = Live()
    live.configure_notification_ask(True)
    monkeypatch.setattr("custom_components.daikin_cycle_ml.native_live.time", NS(time=lambda: NOW, monotonic=lambda: 0.0))
    monkeypatch.setattr("custom_components.daikin_cycle_ml.native_ask_intent.time", NS(time=lambda: NOW, monotonic=lambda: 0.0))
    for number, (action, result, said) in enumerate([
            ("function_approve", "sending", "approved"), ("function_decline", "declined", "declined"),
            (None, "comfort_limit", "superseded")]):
        live.offer(ROOM, str(number), CHANGE, False)
        live.notice_asks.offer(ROOM, str(number), "route", CHANGE, False, NOW)
        center.observe(MODES, {}, NOW)
        assert (len(center.view()), center.view()[-1 if not number else 0]["mode"]) == (number + 1, "ask")
        assert center.log[-1]["status"] == "pending"
        if action:
            live.answer({"action": action, "feature": ROOM, "ticket": live.offers[ROOM].ticket})
        live.finish({ROOM: result})
        if said == "declined":
            live.finish({})
        center.observe(MODES, {}, NOW + 1)
        assert (len(center.log), center.log[-1]["status"]) == (number + 1, said)
    # #1845: the request also says how long the plan behind it runs
    slot = {"start": NOW + 600, "end": NOW + 7800}
    live.notice_asks.offer(nc.FEATURES["preheat"], "plan", "route", CHANGE, False, NOW)
    center.observe(MODES, {"ts": NOW, "actions": [{"kind": "preheat", **slot}, {"kind": "dhw_reheat", "start": NOW, "end": NOW + 60}]}, NOW)
    asked = next(row for row in center.log if row["mode"] == "ask" and row["status"] == "pending")
    assert (asked["start"], asked["end"]) == tuple(slot.values())
    center.log[:] = [row for row in center.log if row["mode"] == "ask" and row is not asked]
    live.finish({})
    center.entry.async_create_background_task.assert_not_called()
    # A message that was still being delivered does not undo the answer.
    line = center.log[-1]
    center.record(nc.Entry("ask", "pending", NOW, feature=ROOM, audit=line["_audit"]))
    assert center.log[-1] == line
    center.answered("damped_lwt_comfort_trim", declined=False, returning=True)
    center.answered("damped_lwt_comfort_trim", declined=True, returning=False)
    assert [(row["status"], row.get("stage")) for row in center.log[-2:]] == [("approved", "return"), ("declined", None)]
