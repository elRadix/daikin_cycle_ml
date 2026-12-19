"""#645 PR4: Ask mode ("Apply?") and the daily advice digest.

The engine marks an advice approved; the integration sends one actionable
notification per advice of a blueprint in Ask mode (mobile app actions),
holds it back in quiet hours, approves or dismisses it on a tap, runs the
automation at once, and sends an opt-in daily digest. The blueprints in
Ask mode report ``ask`` and apply exactly the approved step.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.daikin_cycle_ml import advice_ask as aa
from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import advice as adv
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
from tests.test_574_blueprint_support import _setup
from tests.test_574_blueprints import HASS, TRIM, _automation_attrs, _run, _stop
from tests.test_574_blueprints import _setup as _bp_setup

TRIM_ADVICE = {"automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim", "kind": "advice",
               "action": "Water offset 0 → 1 K", "best_time": "now", "why": "Room 20.0 °C, target 21 °C",
               "comfort": "warmer room within about 3.0 h", "comfort_k": 1, "expires_h": 3}


# ---------- engine ----------

def test_engine_approve_follow_and_expire() -> None:
    st: dict[str, Any] = {}
    rec = adv.record(st, now=100.0, automation="a.x", blueprint="b", role="lwt_offset",
                     data={"action": "Up", "ask": True, "expires_h": 1})
    assert rec["ask"] is True and rec["status"] == "open"
    none = adv.record({}, now=1.0, automation="a.y", blueprint="b", role="x", data={"action": "", "ask": True})
    assert "ask" not in none
    assert adv.approve(st, "nope", 101.0) is None
    assert adv.approve(st, rec["id"], 100.0 + 7200) is None           # expired
    assert adv.approve(st, rec["id"], 101.0)["status"] == "approved"
    assert adv.approve(st, rec["id"], 102.0) is None                  # once
    assert [r["status"] for r in adv.open_advice(st, 103.0)] == ["approved"]
    assert adv.followed(st, "a.x", 104.0) and rec["status"] == "followed"
    assert adv.score(st, 105.0, 7)["approved"] == 1
    # an approved advice that is never applied expires and is scored
    rec2 = adv.record(st, now=200.0, automation="a.x", blueprint="b", role="lwt_offset",
                      data={"action": "Down", "ask": True, "expires_h": 1})
    adv.approve(st, rec2["id"], 201.0)
    assert adv.settle(st, 201.0 + 3600) >= 2 and rec2["status"] == "expired" and "outcome" in rec2
    # superseded and dismissed from approved
    rec3 = adv.record(st, now=300.0, automation="a.x", blueprint="b", role="x", data={"action": "A"})
    adv.approve(st, rec3["id"], 301.0)
    adv.record(st, now=302.0, automation="a.x", blueprint="b", role="x", data={"action": "B"})
    assert rec3["status"] == "superseded"
    last = st["advice"][-1]
    adv.approve(st, last["id"], 303.0)
    assert adv.dismiss(st, last["id"], 304.0)["status"] == "dismissed"


def test_texts_lines_and_parse() -> None:
    class C:
        options = {"notification_language": "nl"}

        def _notify_language(self, opts: dict[str, Any]) -> str:
            return str(opts["notification_language"])

    assert aa.texts(C())["apply"] == "Toepassen"
    assert aa.texts(object())["apply"] == "Apply"
    lines = aa.advice_lines({"automation": "automation.trim", "action": "Up", "why": "cold", "best_time": "now"},
                            aa.TEXTS["en"])
    assert lines == ["Automation: Up", "When: now", "Why: cold"]
    assert aa.parse_action("DCM_ADVICE_APPLY|automation.trim:5") == ("apply", "automation.trim:5")
    assert aa.parse_action("DCM_ADVICE_DISMISS|x") == ("dismiss", "x")
    for bad in (None, "", "OTHER|x", "DCM_ADVICE_APPLY", "DCM_ADVICE_APPLY|"):
        assert aa.parse_action(bad) is None
    for lang, t in aa.TEXTS.items():
        assert set(t) == set(aa.TEXTS["en"]), lang
        assert t["score"].format(advice=1, followed=1, right=1, scored=1)


@pytest.mark.parametrize("language", ["en", "nl", "fr", "it"])
def test_advice_does_not_show_raw_entity_ids(hass: HomeAssistant, language: str) -> None:
    hass.states.async_set("automation.room", "on")
    advice = {"automation": "automation.room", "action": "Start the heating (climate.test_room)"}
    assert aa.advice_lines(advice, aa.TEXTS[language], hass) == [
        f"{aa.TEXTS[language]['automation']}: Start the heating"
    ]


# ---------- integration ----------

async def _entry(hass: HomeAssistant, **opts: Any) -> Any:
    from tests.test_574_control import _fake_component

    entry = await _setup(hass, {"compressor_rps_threshold": 3, **opts})
    # #1159: a service registration alone is insufficient to identify an enabled Ask automation.
    _fake_component(hass, "automation", {"automation.trim": f"elRadix/{TRIM}"},
                    {"automation.trim": {"run_mode": "ask"}})
    hass.states.async_set("automation.trim", "on")
    return entry


async def test_ask_sends_apply_and_dismiss_actions(hass: HomeAssistant) -> None:
    sent = async_mock_service(hass, "notify", "mobile_app_phone")
    entry = await _entry(hass, notify_service="notify.mobile_app_phone")
    hass.states.async_set("automation.trim", "on", {"friendly_name": "Comfort trim"})
    res = await hass.services.async_call(DOMAIN, "report_action", {**TRIM_ADVICE, "ask": True},
                                         blocking=True, return_response=True)
    await hass.async_block_till_done()
    rid = res["advice_id"]
    [call] = sent
    assert call.data["title"] == "Daikin Cycle ML - apply this advice?"
    assert call.data["message"].startswith("Comfort trim: Water offset 0 → 1 K")
    assert "Effect: warmer room within about 3.0 h" in call.data["message"]
    assert call.data["data"]["actions"] == [{"action": f"DCM_ADVICE_APPLY|{rid}", "title": "Apply"},
                                            {"action": f"DCM_ADVICE_DISMISS|{rid}", "title": "Dismiss"}]
    assert call.data["data"]["tag"] == "advice_automation_trim"
    # Advise mode (no ask): no question
    await hass.services.async_call(DOMAIN, "report_action", TRIM_ADVICE, blocking=True)
    await hass.async_block_till_done()
    assert len(sent) == 1
    # a tap on Apply: approved, the automation runs at once
    trig = async_mock_service(hass, "automation", "trigger")
    await hass.services.async_call(DOMAIN, "report_action", {**TRIM_ADVICE, "ask": True}, blocking=True)
    await hass.async_block_till_done()
    tracker = control.tracker_of(entry.runtime_data)
    rid = tracker.state["advice"][-1]["id"]
    hass.bus.async_fire(aa.EVENT_ACTION, {"action": f"DCM_ADVICE_APPLY|{rid}"})
    await hass.async_block_till_done()
    assert tracker.state["advice"][-1]["status"] == "approved"
    assert trig[0].data["entity_id"] == "automation.trim"
    # the blueprint's write marks it followed
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim", "kind": "step",
        "entity": "number.x", "old": 0, "new": 1}, blocking=True)
    assert tracker.state["advice"][-1]["status"] == "followed"
    # a second tap, another integration's action, Dismiss
    hass.bus.async_fire(aa.EVENT_ACTION, {"action": f"DCM_ADVICE_APPLY|{rid}"})
    hass.bus.async_fire(aa.EVENT_ACTION, {"action": "OTHER"})
    await hass.services.async_call(DOMAIN, "report_action", {**TRIM_ADVICE, "ask": True}, blocking=True)
    await hass.async_block_till_done()
    rid = tracker.state["advice"][-1]["id"]
    hass.bus.async_fire(aa.EVENT_ACTION, {"action": f"DCM_ADVICE_DISMISS|{rid}"})
    await hass.async_block_till_done()
    assert tracker.state["advice"][-1]["status"] == "dismissed" and len(trig) == 1


async def test_ask_respects_quiet_hours_and_falls_back(hass: HomeAssistant) -> None:
    created = async_mock_service(hass, "persistent_notification", "create")
    entry = await _entry(hass)                                  # no notify target: persistent
    await hass.services.async_call(DOMAIN, "report_action", {**TRIM_ADVICE, "ask": True}, blocking=True)
    await hass.async_block_till_done()
    assert created[-1].data["title"] == "Daikin Cycle ML - apply this advice?"
    assert created[-1].data["notification_id"] == f"{DOMAIN}_advice_automation_trim"
    assert "Efficiency card (Control → Advice)" in created[-1].data["message"]
    coord = entry.runtime_data
    with patch("custom_components.daikin_cycle_ml.blueprint_support._quiet_now", return_value=True):
        out = await aa.async_ask(hass, coord, {"id": "a:1", "automation": "automation.trim", "action": "Up"})
    assert out == {"sent": False, "reason": "quiet_hours"}
    coord.options = {**coord.options, "persistent_enabled": False}
    out = await aa.async_ask(hass, coord, {"id": "a:1", "automation": "automation.trim", "action": "Up"})
    assert out == {"sent": False, "reason": "no_target"}


async def test_actions_only_for_notify_services(hass: HomeAssistant) -> None:
    """A notify entity (Telegram) takes a plain message: no actions."""
    sent = async_mock_service(hass, "notify", "send_message")
    hass.states.async_set("notify.telegram_chat", "unknown")
    entry = await _entry(hass)
    ok = await entry.runtime_data._dispatch_notify("notify.telegram_chat", "hi", data={"actions": [1]}, title="Advice")
    await hass.async_block_till_done()
    assert sent[0].data["title"] == "Advice"
    assert ok and "data" not in sent[0].data and sent[0].data["entity_id"] == "notify.telegram_chat"


async def test_approve_advice_service(hass: HomeAssistant) -> None:
    entry = await _entry(hass)
    trig = async_mock_service(hass, "automation", "trigger")
    res = await hass.services.async_call(DOMAIN, "report_action", {**TRIM_ADVICE, "ask": True},
                                         blocking=True, return_response=True)
    out = await hass.services.async_call(DOMAIN, "approve_advice", {"advice_id": res["advice_id"]},
                                         blocking=True, return_response=True)
    await hass.async_block_till_done()
    assert out == {"approved": res["advice_id"], "automation": "automation.trim"} and len(trig) == 1
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "approve_advice", {"advice_id": res["advice_id"]}, blocking=True)
    assert err.value.translation_key == "advice_not_open"
    # a script's advice is approved but nothing is triggered (a script runs when you run it)
    res = await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "script.sync", "blueprint": "p1p2_curve_sync", "kind": "advice", "action": "Write"},
        blocking=True, return_response=True)
    await hass.services.async_call(DOMAIN, "approve_advice", {"advice_id": res["advice_id"]}, blocking=True)
    await hass.async_block_till_done()
    assert len(trig) == 1
    entry.runtime_data.control = None
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "approve_advice", {"advice_id": "x"}, blocking=True)


async def test_daily_digest(hass: HomeAssistant) -> None:
    sent = async_mock_service(hass, "notify", "mobile_app_phone")
    entry = await _entry(hass, notify_service="notify.mobile_app_phone")
    coord = entry.runtime_data
    tracker = control.tracker_of(coord)
    assert await aa.async_digest(hass, coord, tracker.state) == {"sent": False, "reason": "off"}
    coord.options = {**coord.options, aa.OPT_DIGEST: True}
    await aa.async_digest(hass, coord, tracker.state)
    await hass.async_block_till_done()
    assert sent[-1].data["message"] == ("This week: 0 advice, 0 followed, 0 of 0 right."
                                        "\n\nNo open advice.")
    assert sent[-1].data["title"] == "Daikin Cycle ML - advice today"
    assert "data" not in sent[-1].data
    await hass.services.async_call(DOMAIN, "report_action", TRIM_ADVICE, blocking=True)
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.room", "blueprint": "room_temp_climate_start_stop", "kind": "advice",
        "action": "", "no_advice_reason": "on target"}, blocking=True)
    # the scheduled run: once in the 18:00 hour of a day
    n = len(sent)
    with patch.object(aa.dt_util, "now", return_value=dt_util.now().replace(hour=aa.DIGEST_HOUR, minute=5)):
        await tracker._on_digest(None)
        await tracker._on_digest(None)                      # same day: not again
    await hass.async_block_till_done()
    assert len(sent) == n + 1
    msg = sent[-1].data["message"]
    assert "This week: 1 advice, 0 followed" in msg and "Automation: Water offset 0 → 1 K" in msg
    assert not any(line.startswith("room:") for line in msg.splitlines())
    with patch.object(aa.dt_util, "now", return_value=dt_util.now().replace(hour=aa.DIGEST_HOUR - 1)):
        await tracker._on_digest(None)
    assert len(sent) == n + 1
    async_fire_time_changed(hass, dt_util.utcnow() + __import__("datetime").timedelta(minutes=11))
    await hass.async_block_till_done()


# ---------- blueprints in Ask mode ----------

CONTROL = "sensor.dcm_control"


@HASS
async def test_trim_asks_then_applies_the_approved_step(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    freezer.tick(7200)
    attrs = _automation_attrs()
    attrs["entity_map"]["sensor"]["control"] = CONTROL
    calls = await _bp_setup(hass, tmp_path, TRIM, {"run_mode": "ask", "cooldown_hours": 2}, attrs)
    await _run(hass)
    rep = calls["daikin_cycle_ml.report_action"][-1].data
    assert rep["kind"] == "advice" and rep["ask"] is True and rep["action"] == "Water offset 0 → 1 K"
    assert not calls["number.set_value"]
    # approved, but for another step: still nothing written
    hass.states.async_set(CONTROL, "blueprint", {"controllers": {}, "advice": [
        {"automation": "automation.bp", "action": "Water offset 0 → -1 K", "status": "approved"}]})
    await _run(hass)
    assert not calls["number.set_value"]
    # approved exactly this step: written and reported
    hass.states.async_set(CONTROL, "blueprint", {"controllers": {}, "advice": [
        {"automation": "automation.bp", "action": "Water offset 0 → 1 K", "status": "approved"}]})
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [1]
    assert calls["daikin_cycle_ml.report_action"][-1].data["kind"] == "step"
    await _stop(hass)


async def test_expired_record_without_a_loaded_entity_cannot_authorize(hass: HomeAssistant) -> None:
    entry = await _entry(hass)
    tracker = entry.runtime_data.control
    result = await hass.services.async_call(DOMAIN, "report_action", {**TRIM_ADVICE, "ask": True},
                                            blocking=True, return_response=True)
    tracker.state["advice"][-1]["expires_ts"] = 1
    assert tracker.approve_advice(result["advice_id"]) is None
