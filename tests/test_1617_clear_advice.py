"""#1617: an advice names the proposal, the readings behind it and whether it is new. For every function."""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import UTC, datetime
from types import SimpleNamespace as NS
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import native_advice_notice as notice
from custom_components.daikin_cycle_ml.engine import native_advice_words as words
from custom_components.daikin_cycle_ml.engine.native_action_facts import TRIM
from custom_components.daikin_cycle_ml.engine.native_notification_format import render_notification
from custom_components.daikin_cycle_ml.native_notification_center import _ADVICE
from custom_components.daikin_cycle_ml.native_profiles import HOT, MILD, PRICE, ROOM, SCHEDULE, SUN
from tests.test_1433_native_notification_center import NOW, _runtime
from tests.test_1584_action_facts import MOVE, SOLAR
from tests.test_652_planner_card import FRONT, LANGS

# Prod 1, 24 December 13:24: 22.2 °C in the room, 21.5 °C wanted, heating water 27.1 °C.
AUTO = {"room_c": 22.2, "room_setpoint_c": 21.5, "outdoor_c": 14.4, "lw_setpoint_c": 27.1, "heating": True, "run_min": 42.0,
        "solar_boost": SOLAR, "price_shift": {"want": "preheat", "window": {"start": NOW, "end": NOW + 3600}},
        "dhw_boost": {"target_c": 55.0}}
COORD = NS(dhw_schedule={"move_plan": {"boost": MOVE}}, dhw_usage={"comfort_plan": {"tank_c": 48.0}})
LIMITS = {"target_c": 21.5, "band_k": 0.3, "step_k": -1, "min_lwt_c": 25, "max_lwt_c": 50}


def advise(feature: str, decision: str, **extra: Any) -> dict[str, Any]:
    return {"requested_modes": {feature: "advise"}, "native_advice": {"decisions": {feature: decision}, "trim": LIMITS, **extra}}


@pytest.fixture
def center(hass: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    made, runtime = _runtime(hass, monkeypatch)
    runtime.tracker.coordinator = COORD
    made.auto = AUTO
    made.store.async_delay_save = lambda *_: None
    return made


def said(center: Any, language: str = "nl") -> str:
    row = max(center.log, key=lambda r: r["ts"])
    return render_notification(language=language, category="advice", status=row["status"], model="EPRA12EAV3", observed_at=row["ts"], tz=UTC,
                               feature=row["feature"], reason=row["reason"], command_sent=False, facts=row["facts"], proposal=row["proposal"],
                               prior_proposal=row.get("prior_proposal"), prior_at=row.get("prior_at"),
                               prior_value=row.get("prior_value"))[1]


def test_the_comfort_correction_says_what_to_change_and_why(center: Any) -> None:
    center.observe(advise(TRIM, "room_warm"), {}, NOW)
    row = center.view()[0]
    assert row["status"] == "new" and row["proposal"] == "room_warm" and row["facts"] == {
        "room_c": 22.2, "room_target_c": 21.5, "comfort_low_c": 21.2, "comfort_high_c": 21.8, "outdoor_c": 14.4,
        "flow_target_c": 27.1, "flow_new_c": 26.1}
    text = said(center)
    for part in ("Advies: De kamer is warmer dan je wilt: maak het verwarmingswater 1 °C koeler.", "Kamer: 22,2 °C", "Gewenste kamertemperatuur: 21,5 °C",
                 "Comfortabel tot: 21,8 °C", "Doel aanvoertemperatuur: 27,1 °C", "Voorgestelde aanvoertemperatuur: 26,1 °C",
                 "Er is niets gewijzigd: deze regeling geeft alleen advies."):
        assert part in text
    assert "Reden:" not in text


async def test_the_same_advice_after_a_hot_water_run_is_not_new(hass: Any, center: Any) -> None:
    await hass.config.async_set_time_zone("UTC")
    center.observe(advise(TRIM, "room_warm"), {}, NOW)
    center.observe(advise(TRIM, "protected_or_stale"), {}, NOW + 600)
    center.observe(advise(TRIM, "room_warm"), {}, NOW + 9000)
    center.observe(advise(TRIM, "inside_deadband"), {}, NOW + 9600)
    center.observe(advise(TRIM, "room_warm"), {}, NOW + 12000)
    assert [r["status"] for r in center.view()] == ["repeated", "repeated", "new"] and center.emit.call_count == 1
    assert center.view()[0]["prior_at"] == NOW                     # the first time, not the last repeat
    assert "Voor het eerst gegeven:" in said(center) and "Zelfde advies" in said(center)
    center.observe(advise(TRIM, "room_cold", trim={**LIMITS, "step_k": 1}), {}, NOW + 13000)
    row = center.view()[0]
    assert (row["status"], row["prior_proposal"], row["facts"]["flow_new_c"]) == ("revised", "room_warm", 28.1)
    assert "Ander advies" in said(center) and "maak het verwarmingswater 1 °C koeler" in said(center) and "1 °C warmer" in said(center)
    center.observe(advise(TRIM, "room_warm"), {}, NOW + 13600)
    assert center.view()[0]["status"] == "revised" and center.emit.call_count == 2       # back again: the log says so, no message


def test_a_row_from_before_this_version_counts(center: Any) -> None:
    center.log = [{"mode": "advise", "feature": TRIM, "status": "updated", "ts": NOW - 60, "reason": "room_warm"}]
    center.observe(advise(TRIM, "room_warm"), {}, NOW)
    assert center.view()[0]["status"] == "repeated" and center.view()[0]["prior_at"] == NOW - 60


def test_the_water_limit_of_the_settings_is_said(center: Any) -> None:
    center.auto = {**AUTO, "lw_setpoint_c": 25.4}
    center.observe(advise(TRIM, "room_warm"), {}, NOW)
    assert center.view()[0]["proposal"] == "trim_limit" and "flow_new_c" not in center.view()[0]["facts"]
    assert words.advised("room_warm", {}, {}) == "room_warm"


@pytest.mark.parametrize(("feature", "decision", "proposal", "facts"), [
    (ROOM, "consider_stop", "consider_stop", {"room_c": 22.2, "room_target_c": 21.5, "outdoor_c": 14.4, "ran_min": 42.0}),
    (ROOM, "consider_start", "consider_start", {"room_c": 22.2, "room_target_c": 21.5, "outdoor_c": 14.4}),
    (MILD, "turnover_risk", "turnover_risk", {"room_c": 22.2, "outdoor_c": 14.4}),
    (SCHEDULE, "quiet_window", "quiet_window", {"room_c": 22.2}),
    (HOT, "review_boost", "review_boost", {"tank_c": 48.0, "tank_target_c": 55.0}),
    (HOT, "review_schedule_move", "review_schedule_move", {"tank_c": 48.0, "usual": "11:00", "moved": "13:30", "solar_kwh": 1.1}),
    (SUN, "review_solar", "review_solar", {"spare_kwh": 3.4, "battery_pct": 80.0, "room_c": 22.2}),
    (PRICE, "review_price_window", "price_preheat", {"room_c": 22.2}),
    ("p1p2_curve_sync", "different", "different", {}),
    ("learning_phase_guard", "pause_dependents", "pause_dependents", {}),
])
def test_every_function_says_what_it_proposes(center: Any, feature: str, decision: str, proposal: str, facts: dict[str, Any]) -> None:
    center.observe(advise(feature, decision), {}, NOW)
    row = center.view()[0]
    assert row["proposal"] == proposal and facts.items() <= (row.get("facts") or {}).items()
    for language in LANGS:
        assert words.WORDS[language][proposal] in render_notification(
            language=language, category="advice", status="new", model="EPRA12EAV3", observed_at=NOW, tz=UTC, feature=feature,
            reason=decision, command_sent=False, facts=row.get("facts"), proposal=proposal)[1]


def test_no_advice_is_without_a_sentence() -> None:
    assert {words.advised(d, LIMITS, {}) for d in _ADVICE} <= set(words.PROPOSALS)
    assert words.advised("review_price_window", {}, {}) == "review_price_window"
    assert words.advised("review_price_window", {}, {"price_shift": {"want": "coast"}}) == "price_coast"
    assert words.sentence("nl", None) is None and words.sentence("nl", "advice") is None


def test_another_time_for_hot_water_is_another_advice(center: Any) -> None:
    center.observe(advise(HOT, "review_schedule_move"), {}, NOW)
    # Other readings, the same proposal: nothing to say.
    center.runtime.tracker.coordinator = NS(dhw_schedule={"move_plan": {"boost": {**MOVE, "solar_kwh": 0.4, "cop": 3.1}}}, dhw_usage={"comfort_plan": {"tank_c": 44.0}})
    center.observe(advise(HOT, "review_schedule_move"), {}, NOW + 30)
    assert len(center.log) == 1 and center.emit.call_count == 1
    center.runtime.tracker.coordinator = NS(dhw_schedule={"move_plan": {"boost": {**MOVE, "start": "14:00"}}}, dhw_usage={})
    for later in (60, 90):
        center.observe(advise(HOT, "review_schedule_move"), {}, NOW + later)
    row = center.view()[0]
    assert (row["status"], row["facts"]["moved"], row["prior_value"]) == ("revised", "14:00", "13:30")
    assert len(center.log) == 2 == center.emit.call_count and "Vorig advies" in said(center) and "(13:30)" in said(center)


def test_another_tank_target_is_another_advice(center: Any) -> None:
    center.observe(advise(HOT, "review_boost"), {}, NOW)
    center.auto = {**AUTO, "dhw_boost": {"target_c": 58.0}}
    center.observe(advise(HOT, "review_boost"), {}, NOW + 60)
    assert center.view()[0]["prior_value"] == "55 °C" and center.emit.call_count == 2


async def test_one_message_per_local_day(hass: Any, center: Any) -> None:
    await hass.config.async_set_time_zone("Europe/Brussels")

    def at(text: str) -> float:
        return datetime.fromisoformat(text).timestamp()

    def give(ts: float) -> tuple[str, int]:
        center.observe(advise(TRIM, "inside_deadband"), {}, ts - 60)
        center.observe(advise(TRIM, "room_warm"), {}, ts)
        return center.view()[0]["status"], center.emit.call_count

    assert give(at("2027-01-14T08:00+01:00")) == ("new", 1)
    assert give(at("2027-01-14T21:00+01:00")) == ("repeated", 1)        # 13 hours later, the same day
    assert center.view()[0]["prior_at"] == at("2027-01-14T08:00+01:00")
    assert give(at("2027-01-14T23:30+01:00")) == ("repeated", 1)
    assert give(at("2027-01-15T00:30+01:00")) == ("repeated", 2)        # 23:30 UTC, but the next day here
    seen = center._seen()["advice"]
    center.advice = {}                                                  # a restart that lost the last state
    center.observe(advise(TRIM, "room_warm"), {}, at("2027-01-15T09:00+01:00"))
    assert center.emit.call_count == 2
    center.advice, lines = json.loads(json.dumps(seen)), len(center.log)
    center.observe(advise(TRIM, "room_warm"), {}, at("2027-01-15T09:01+01:00"))
    assert len(center.log) == lines


@pytest.mark.parametrize(("feature", "before", "after", "returning", "proposal", "facts"), [
    (ROOM, "heat", "off", False, "consider_stop", {"room_c": 22.2}), (ROOM, "heat", "off", True, "consider_start", {"room_c": 22.2}),
    (MILD, "heat", "off", False, "turnover_risk", {}), (SCHEDULE, "Off", "On", False, "quiet_window", {}),
    (HOT, [{"id": 1}], [{"id": 2}], False, "review_schedule_move", {"moved": "13:30"}), (HOT, -1.0, 58.0, False, "review_boost", {"tank_target_c": 58.0}),
    (SUN, 0.0, 2.0, False, "review_solar", {"before_k": 0.0, "after_k": 2.0}), (SUN, 0.0, 2.0, True, "restore", {"before_k": 2.0, "after_k": 0.0}),
    (PRICE, 21.0, 23.0, False, "price_preheat", {"before_c": 21.0, "after_c": 23.0}),
])
def test_a_question_says_what_yes_would_do(center: Any, feature: str, before: Any, after: Any, returning: bool, proposal: str, facts: dict[str, Any]) -> None:
    got = notice.question(NS(feature=feature, returning=returning, change=NS(before=before, after=after)), AUTO, COORD)     # type: ignore[arg-type]
    assert got["proposal"] == proposal and facts.items() <= got["facts"].items()


def test_a_plan_and_a_supervised_trim_say_it_too(center: Any) -> None:
    center.observe({}, {"ts": NOW, "actions": [{"kind": "coast", "start": NOW + 600, "end": NOW + 4200}]}, NOW)
    row = center.view()[0]
    assert row["proposal"] == "plan_coast" and row["facts"]["room_c"] == 22.2 and "window" not in row["facts"] and "ran_min" not in row["facts"]
    assert notice.trim_question({"baseline": 0, "requested": -1}) == "room_warm" and notice.trim_question({"baseline": 0, "requested": 1}) == "room_cold"
    assert notice.trim_question({"baseline": 0, "requested": 0}) is None and notice.trim_question({}) is None


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_the_card_has_the_same_sentences() -> None:
    code = ("const fs=require('fs'),vm=require('vm'),window={};vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),{window,Number});"
            "const A=window.DaikinPlannerCardParts.advice;process.stdout.write(JSON.stringify({k:A.KEYS,w:A.WORDS}))")
    card = json.loads(subprocess.run(["node", "-e", code, str(FRONT / "dcm-planner-advice.js")], capture_output=True, text=True, check=True).stdout)
    assert card["k"] == [*words.PROPOSALS, *words.LABELS] and set(card["w"]) == set(LANGS) == set(words.WORDS)
    for language in LANGS:
        assert card["w"][language] == list(words.WORDS[language].values())
