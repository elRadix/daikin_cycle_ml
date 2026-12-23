"""#1584: every change of a DCM function is in the logbook, with or without notifications."""
from __future__ import annotations

from datetime import UTC
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.daikin_cycle_ml import native_action_log as action_log
from custom_components.daikin_cycle_ml import native_notification_center as nc
from custom_components.daikin_cycle_ml.const import LANG_DE, LANG_EN, LANG_FR, LANG_IT, LANG_NL
from custom_components.daikin_cycle_ml.engine import native_action_words as words
from custom_components.daikin_cycle_ml.engine.native_notification_format import feature_name, render_notification
from custom_components.daikin_cycle_ml.native_notification_center import NotificationCenter
from custom_components.daikin_cycle_ml.native_notification_setup import Settings
from custom_components.daikin_cycle_ml.native_profiles import HOT, MILD, ROOM, SCHEDULE, SUN
from tests.test_1433_native_notification_center import NOW, _runtime

OFF = {"native_notifications_enabled": False}
MODES = {"requested_modes": {ROOM: "act", HOT: "act"}}


def _change(wanted, before, *, returning=False, sent=NOW, confirmed=None):
    return {"steps": [{"wanted": wanted, "before": before}], "sent": sent, "returning": returning,
            "confirmed_at": confirmed}


def _status(raw, feature=ROOM):
    return {**MODES, "functions": {feature: raw}}


@pytest.mark.parametrize(("name", "wanted", "before", "returning", "code"), [
    (ROOM, "off", "heat", False, "heating_off"), (ROOM, "off", "heat", True, "heating_on"),
    (MILD, "off", "heat", False, "heating_off"), (SCHEDULE, "off", "on", True, "heating_on"),
    (HOT, None, None, False, "schedule_moved"), (HOT, None, None, True, "schedule_restored"),
    (HOT, 50.0, "weather", False, "setting_changed"), (HOT, 50.0, "weather", True, "curve_restored"),
    (HOT, 50.0, 45.0, True, "setting_restored"),
    (SUN, 2.0, 0.0, False, "setting_changed"), (SUN, 2.0, 0.0, True, "setting_restored"),
    (SUN, "on", "off", False, "switched_on"), (SUN, "on", "off", True, "switched_off"),
])
def test_what_a_function_did_in_one_word(name, wanted, before, returning, code):
    got = action_log.actions({name: _change(wanted, before, returning=returning)}, {}, {name: "onecta"})
    assert got[name]["action"] == code and got[name]["via"] == "onecta" and got[name]["by"] is None


async def test_the_logbook_does_not_need_notifications(hass, monkeypatch):
    """The user switched nothing on: heating off at 20:27 was not in the logbook at all."""
    center, _ = _runtime(hass, monkeypatch, **OFF)
    center.send = MagicMock()
    said = {ROOM: {"state": "waiting", "by": "espaltherma", "seconds": 5}}
    center.actions = action_log.actions({ROOM: _change("off", "heat")}, said, {ROOM: "onecta"})
    await center.refresh(_status("sending"), {})
    assert [(row["status"], row["action"], row["via"]) for row in center.view()] == [("sent", "heating_off", "onecta")]
    said[ROOM] = {"state": "confirmed", "by": "espaltherma", "seconds": 60}
    center.actions = action_log.actions({ROOM: _change("off", "heat", confirmed=NOW)}, said, {ROOM: "onecta"})
    await center.refresh(_status("confirmed"), {})
    rows = center.view()
    assert len(rows) == 1                                       # one change is one line
    assert (rows[0]["status"], rows[0]["by"], rows[0]["seconds"]) == ("confirmed", "espaltherma", 60)
    await center.refresh(_status("holding"), {})
    assert len(center.view()) == 1
    center.send.assert_not_called()


async def test_switching_back_on_keeps_who_confirmed_it(hass, monkeypatch):
    center, _ = _runtime(hass, monkeypatch)
    waiting = {ROOM: {"state": "waiting", "by": "espaltherma", "seconds": 0}}
    center.actions = action_log.actions({ROOM: _change("off", "heat", returning=True)}, waiting, {ROOM: "onecta"})
    center.observe(_status("returning"), {}, NOW)
    center.entry.async_create_background_task.assert_not_called()       # the message waits for the answer
    center.actions = {}                                                  # nothing is out any more
    center.observe(_status("confirmed"), {}, NOW + 45)
    row, = center.view()
    assert (row["status"], row["action"], row["by"], row["seconds"]) == ("return_confirmed", "heating_on", "espaltherma", 45)
    center.entry.async_create_background_task.assert_called_once()


async def test_a_restart_repeats_nothing_and_finds_a_missed_change(hass, monkeypatch):
    center, runtime = _runtime(hass, monkeypatch)
    blocked = {**MODES, "functions": {HOT: "readiness_required"}}
    center.observe(blocked, {}, NOW)
    center.observe({**MODES, "functions": {HOT: "idle"}}, {}, NOW + 30)
    center.observe(blocked, {}, NOW + 60)
    assert len(center.view()) == 1                              # the same refusal, and nothing happened since
    center._save()
    saved = center.store.async_delay_save.call_args.args[0]()

    again = NotificationCenter(runtime)
    again.store = MagicMock(async_load=AsyncMock(return_value=saved))
    again.send = MagicMock()
    await again.refresh(blocked, {})
    assert len(again.view()) == 1
    again.store.async_delay_save.assert_not_called()            # nothing new, nothing to write
    again.actions = action_log.actions(
        {ROOM: _change("off", "heat", sent=NOW - 700, confirmed=NOW - 640)},
        {ROOM: {"state": "confirmed", "by": "p1p2", "seconds": 60}}, {ROOM: "p1p2"})
    for _ in range(2):
        await again.refresh(_status("holding"), {})
    row = next(r for r in again.view() if r["feature"] == ROOM)
    assert (row["ts"], row["status"], row["action"], row["by"]) == (NOW - 640, "confirmed", "heating_off", "p1p2")
    assert len(again.view()) == 2
    again.send.assert_not_called()                              # it is too late for a message


async def test_home_assistants_own_logbook(hass, monkeypatch):
    lines = []
    notice = nc.Entry("act", "confirmed", NOW, feature=ROOM, action="heating_off", by="onecta")
    monkeypatch.setattr("homeassistant.components.logbook.async_log_entry", lambda *a: lines.append(a[1:]))
    monkeypatch.setattr(action_log.er, "async_entries_for_config_entry", lambda *_a: [
        SimpleNamespace(translation_key="other", entity_id="sensor.other"),
        SimpleNamespace(translation_key="control", entity_id="sensor.pump_control")])
    action_log.to_logbook(hass, "entry", "nl", notice)
    assert lines == []                                          # Home Assistant runs without a logbook
    hass.config.components.add("logbook")
    action_log.to_logbook(hass, "entry", "nl", notice)
    action_log.to_logbook(hass, "entry", "nl", nc.replace(notice, by=None))
    action_log.to_logbook(hass, "entry", "nl", nc.replace(notice, action=None))
    name = feature_name("nl", ROOM)
    assert lines == [("Daikin Cycle ML", f"{name}: Verwarming uitgeschakeld · Bevestigd door Onecta", "daikin_cycle_ml", "sensor.pump_control"),
                     ("Daikin Cycle ML", f"{name}: Verwarming uitgeschakeld", "daikin_cycle_ml", "sensor.pump_control")]


@pytest.mark.parametrize("language", [LANG_EN, LANG_NL, LANG_FR, LANG_IT, LANG_DE])
def test_the_message_says_what_happened(language):
    text = words.WORDS[language]
    assert all(text.values()) and len(text) == len(words.ACTIONS) + 4
    _, body = render_notification(model="EPRA12EAV3", observed_at=NOW, tz=UTC, category="act", feature=ROOM, status="confirmed", language=language,
                                  action="heating_off", via="onecta", by="espaltherma", seconds=60.4)
    assert text["heating_off"] in body and "Onecta" in body and "ESPAltherma" in body and "60 s" in body
    assert words.lines(language, "schedule_moved", None, "onecta", None)[-1] == f"{text['by']}: Onecta"
    assert words.lines(language, "schedule_moved", None, None, None) == [f"{text['action']}: {text['schedule_moved']}"]
    assert words.lines(language, "arbitrary", "onecta", None, None) == []


def test_messages_go_where_the_alerts_go_until_you_choose():
    assert Settings.read({"notify_service": "notify.telegram_home"}).notify == "notify.telegram_home"
    assert Settings.read({"notify_service": "notify.telegram_home", "native_notify_target": "notify.phone"}).notify == "notify.phone"
    assert Settings.read({"notify_service": "notify.telegram_home", "native_notify_mobile": "notify.mobile_app_x"}).notify == ""
    assert Settings.read({"notify_service": "light.living"}).notify == ""
