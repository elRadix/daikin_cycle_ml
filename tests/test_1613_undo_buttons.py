"""#1613: one button under a message about an automatic change puts the original back and lets the function wait."""
from __future__ import annotations

import time
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml import native_pause as np
from custom_components.daikin_cycle_ml.native_notification_center import Entry
from custom_components.daikin_cycle_ml.native_notification_channels import ChannelAction
from custom_components.daikin_cycle_ml.native_profiles import GUARD, HOT, ROOM
from tests.test_1086_live_provider import blueprint, real_reload  # noqa: F401
from tests.test_1433_native_notification_center import NOW, USER, _runtime
from tests.test_1535_room_stop import make
from tests.test_1581_onecta_schedule import ORIGINAL, unit, until  # noqa: F401


def _change(feature=ROOM, status="confirmed", action="heating_off", mode="act"):
    return Entry(mode, status, NOW, feature=feature, action=action, command="confirmed")


@pytest.mark.parametrize(("entry", "offered"), [
    (_change(), True), (_change(mode="ask"), True), (_change(HOT, action="schedule_moved"), True),
    (_change(GUARD), False), (_change(action=None), False), (_change(mode="off"), False),
    (_change(status="return_confirmed", action="heating_on"), False)])
def test_only_a_change_in_force_can_be_undone(entry, offered):
    pauses = np.Pauses()
    pauses.offer(entry, NOW)
    assert bool(pauses.buttons) is offered


def test_a_pause_ends_by_itself_and_can_end_early():
    pauses = np.Pauses()
    pauses.offer(_change(), NOW)
    assert pauses.press(ROOM, NOW) is True and pauses.press(ROOM, NOW) is None
    assert pauses.active(NOW) == {ROOM: NOW + 4 * 3600}
    pauses.offer(_change(), NOW)
    assert not pauses.buttons                                    # already undone while its confirmation came in
    pauses.offer(_change(status="return_confirmed", action="heating_on"), NOW)
    pauses.ended(ROOM)                                           # only the button of a change ends with that change
    assert pauses.press(ROOM, NOW) is False and not pauses.active(NOW)
    pauses.offer(_change(), NOW)
    pauses.ended(ROOM)
    assert pauses.press(ROOM, NOW) is None
    pauses.offer(_change(), NOW)
    assert pauses.press(ROOM, NOW + 25 * 3600) is None           # an old message
    pauses.offer(_change(), NOW)
    pauses.press(ROOM, NOW)
    assert not pauses.active(NOW + 4 * 3600)


def test_a_pause_can_start_without_a_message():
    pauses = np.Pauses()
    pauses.offer(_change(), NOW)
    assert pauses.start(ROOM, NOW) is True and not pauses.buttons and pauses.active(NOW) == {ROOM: NOW + 4 * 3600}
    assert pauses.start(ROOM, NOW) is False and pauses.start("damped_lwt_comfort_trim", NOW) is False


def test_only_a_sound_saved_pause_is_used():
    pauses = np.Pauses()
    pauses.load(None, NOW)
    pauses.load({ROOM: NOW + 60, HOT: NOW - 1, GUARD: NOW + 60, "solar_boost": float("inf"), "quiet_hours": "x"}, NOW)
    assert pauses.until == {ROOM: NOW + 60}
    pauses.clear(ROOM)
    assert not pauses.until


@pytest.mark.parametrize("language", ["en", "pl", "nl", "fr", "it", "de", "xx"])
def test_words(language):
    labels = {np.label(language, _change(action=a), np.Button(False, 0, "")) for a in ("heating_off", "schedule_moved", "switched_on")}
    labels.add(np.label(language, _change(), np.Button(True, 0, "")))
    assert len(labels) == 4 and all(0 < len(text) <= 40 for text in labels)
    assert "15:05" in np.reply(language, True, "15:05")
    assert len({np.reply(language, answer) for answer in (True, False, None)}) == 3


async def test_the_message_carries_the_button_and_the_answer_is_kept(hass, monkeypatch):
    center, runtime = _runtime(hass, monkeypatch, notification_language="nl")
    change = _change(HOT, action="schedule_moved")
    center.emit(change)
    await center.send(change, "", False)
    sent = center.channels.async_send.await_args.args[1]
    assert sent.eligible and sent.key == "change:" + HOT and sent.labels == ("Houd mijn eigen tijd", "Open Home Assistant")
    assert sent.audit == change.audit
    stranger = ChannelAction(sent.key, True, "someone-else", "telegram", sent.audit)
    assert "Daikin Cycle ML" in await center.answer(stranger) and not center.pauses.until
    assert center.view()[0]["status"] == "unauthorized"
    answer = replace(stranger, user_id=USER)
    text = await center.answer(answer)
    assert text.startswith("Je antwoord is bewaard. DCM zet de oorspronkelijke instelling terug en wacht tot ")
    assert center.view()[0]["status"] == "paused" and center._seen()["paused"] == {HOT: NOW + 12 * 3600}
    runtime.schedule.assert_called_once()
    assert "geldt niet meer" in await center.answer(answer)
    assert runtime.schedule.call_count == 1
    # The message about the return lets the function continue.
    back = _change(HOT, "return_confirmed", "schedule_restored")
    center.emit(back)
    await center.send(back, "", False)
    resume = center.channels.async_send.await_args.args[1]
    assert resume.labels[0] == "Laat DCM weer regelen" and resume.audit == back.audit
    later = _change(HOT, "return_confirmed", "schedule_restored")
    await center.send(later, "", False)                          # another message than the one with the button
    assert not center.channels.async_send.await_args.args[1].eligible
    assert "geldt niet meer" in await center.answer(answer)  # old undo cannot resume the later offer
    assert center.pauses.until and center.pauses.buttons[HOT].audit == back.audit
    assert await center.answer(replace(answer, audit=resume.audit)) == "Je antwoord is bewaard. DCM mag weer regelen."
    assert not center.pauses.until and center.view()[0]["status"] == "resumed"
    for status in ("paused", "resumed"):
        assert "NIET BESCHIKBAAR" not in center.render(Entry("act", status, NOW, feature=HOT))[0]
    center.close()
    count = len(center.log)
    await center.answer(answer)
    assert len(center.log) == count


@pytest.mark.parametrize("mode", ["act", "ask"])
async def test_heating_comes_back_at_once_and_stays_on(hass, tmp_path, mode):
    s = await make(hass, tmp_path, ROOM, mode=mode)
    await s.start()
    result = await s.run()
    if mode == "ask":
        await s.run(approved=result[4:], approved_at=s.now)
    s.observe()
    assert await s.run() == "confirmed" and await s.run() == "holding"
    s.live = replace(s.live, paused=True)
    assert await s.run() == "returning"                          # the room is still warm: nothing else would end this
    assert s.calls[-1] == ("climate.set_hvac_mode", {"entity_id": "climate.hp", "hvac_mode": "heat"})
    s.observe()
    assert await s.run() == "confirmed"
    count = len(s.calls)
    assert await s.run() == np.PAUSED == await s.run() and len(s.calls) == count
    s.live = replace(s.live, paused=False)
    result = await s.run()
    assert result == "sending" or result.startswith("ask:")


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_keep_my_own_time_from_message_to_heat_pump(unit):  # noqa: F811
    """The moved hot-water block goes back to the original in the Daikin cloud, and is not moved again."""
    s, o, center = unit, unit.onecta, unit.runtime.notifications
    monday = o.monday()
    await s.allow()
    await until(s, ("holding",))
    assert o.monday() != monday and not center.pauses.buttons[HOT].resume
    center.settings = replace(center.settings, enabled=True, admin="me")
    await center.answer(ChannelAction("change:" + HOT, True, "me", "telegram", center.pauses.buttons[HOT].audit))
    await until(s, (np.PAUSED,))
    assert o.cloud == ORIGINAL and len(o.writes) == 2
    assert center.pauses.buttons[HOT].resume and list(s.runtime.status["paused_functions"]) == [HOT]
    for _ in range(3):
        assert await s.scan(tick=60) == np.PAUSED
    # The pause is in the store, so a restart does not move the run again.
    assert center._seen()["paused"][HOT] > time.time()
    await s.command("resume_function", feature=HOT)              # the button in Planner
    assert center.view()[0]["status"] == "resumed" and not center.pauses.until
    await s.command("resume_function", feature=HOT)              # nothing left to end
    assert len(o.writes) == 2 or o.monday() != monday
    await s.command("pause_function", feature=HOT)               # #1828: "Undo" in the logbook of Planner
    assert center.view()[0]["status"] == "paused" and center.pauses.until[HOT] > time.time()
    logged = len(center.view())
    await s.command("pause_function", feature=HOT)               # already waiting: nothing new
    assert len(center.view()) == logged
    view = await s.command("read_profiles")
    await s.command("stop_function", feature=HOT, scope=view["profiles"][HOT]["scope"], revision=view["revision"])
    assert not center.pauses.until                               # a new choice in Planner ends the pause


async def test_old_undo_cannot_consume_new_occurrence(hass, monkeypatch):
    center, runtime = _runtime(hass, monkeypatch, notification_language="nl")
    old = _change()
    center.emit(old)
    await center.send(old, "", False)
    sent = center.channels.async_send.await_args.args[1]
    answer = ChannelAction(sent.key, True, USER, "mobile_app", sent.audit)
    # The next change is recorded before its async notification has arrived.
    current = _change()
    center.emit(current)
    assert center.pauses.buttons[ROOM].audit == current.audit != old.audit
    text = await center.answer(answer)
    assert "geldt niet meer" in text
    assert center.pauses.buttons[ROOM].audit == current.audit
    assert not center.pauses.until
    runtime.schedule.assert_not_called()
    # Missing identities, wrong feature, and a negative action for this
    # single-button offer all fail closed without consuming anything.
    for wrong in (replace(answer, audit=None), replace(answer, audit="unknown"),
                  replace(answer, key="change:" + HOT, audit=current.audit),
                  replace(answer, approve=False, audit=current.audit)):
        assert "geldt niet meer" in await center.answer(wrong)
        assert center.pauses.buttons[ROOM].audit == current.audit
    other = _change(HOT, action="schedule_moved")
    center.emit(other)
    assert "geldt niet meer" in await center.answer(replace(answer, key="change:" + HOT, audit=current.audit))
    assert center.pauses.buttons[HOT].audit == other.audit
    latest = replace(answer, audit=current.audit)
    assert "Je antwoord is bewaard" in await center.answer(latest)
    assert ROOM in center.pauses.until and HOT not in center.pauses.until
    assert "geldt niet meer" in await center.answer(latest)
    runtime.schedule.assert_called_once()
    # An expired current offer is rejected and does not schedule another scan.
    monkeypatch.setattr("custom_components.daikin_cycle_ml.native_notification_center.time.time", lambda: NOW + 25 * 3600)
    assert "geldt niet meer" in await center.answer(replace(answer, key="change:" + HOT, audit=other.audit))
    assert HOT not in center.pauses.until
    runtime.schedule.assert_called_once()


async def test_the_continue_button_survives_an_interrupted_scan(hass, monkeypatch):
    """The scan that saw the original setting come back was interrupted: the next one only says "paused"."""
    center, _ = _runtime(hass, monkeypatch)
    now = time.time()

    def seen(state):
        return {"functions": {HOT: state}, "function_modes": {HOT: "act"}, "requested_modes": {HOT: "act"}}

    center.pauses.start(HOT, now)
    await center.refresh(seen("returning"), {})
    center.running[HOT] = replace(center.running[HOT], action="schedule_restored")
    await center.refresh(seen(np.PAUSED), {})
    assert center.pauses.buttons[HOT].resume and center.view()[0]["status"] == "return_confirmed"
    lines = len(center.view())
    await center.refresh(seen(np.PAUSED), {})
    assert len(center.view()) == lines
