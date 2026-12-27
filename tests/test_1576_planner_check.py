"""#1576: every Planner tab and function form, checked against a live installation.

Live values, 2026-12-23 15:25: tank 53.5 °C, setting 53.2 °C, evening use from 21:00,
next reheat 11:00, Room start/stop in control, no sensor for the Onecta schedule."""
from copy import deepcopy
import json
from pathlib import Path
import re
import subprocess
from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml import native_background, native_decisions, native_routes, native_standalone
from custom_components.daikin_cycle_ml.engine import dhw_comfort, dhw_extra
from custom_components.daikin_cycle_ml.native_prediction import defer
from custom_components.daikin_cycle_ml.native_profiles import CATALOG, HOT, ROOM, fields
from custom_components.daikin_cycle_ml.native_provider import Blocked
from tests.test_1086_profiles import decide, native
from tests.test_1461_p1p2_review import site
from tests.test_1463_route_fallback import item, select
from tests.test_652_planner_card import NOON, _clock, _node, _states, _text
from tests.test_dhw_comfort_advice import H, NOW, _inputs

FRONT = Path(__file__).parents[1] / "custom_components/daikin_cycle_ml/frontend"
LANGUAGES = {"en", "nl", "fr", "it", "de", "pl"}


def _words():
    code = "global.window={};require(process.argv[1]);console.log(JSON.stringify(window.DcmNativeWords))"
    run = subprocess.run(["node", "-e", code, str(FRONT / "dcm-native-words.js")], capture_output=True, text=True, check=True)
    return json.loads(run.stdout)


def _full(**over):
    """A tank at its setting that the use at 10:00 empties; the reheat is at 12:00."""
    args = _inputs()
    args.update(tank_c=53.5, setpoint_c=53.2, **over)
    args["learned"]["weekdays"]["monday"]["slots"] = [{"slot": 20, "kwh_draw": 3.5, "p": 0.8}]
    return args


# --- the reserve advice never asks to heat a full tank ---

def test_a_full_tank_is_reheated_after_its_use_and_not_now():
    out = dhw_comfort.plan(**_full())
    assert out["status"] == "low" and out["until_ts"] == NOW + 2 * H
    assert out["next"] == {"start_ts": NOW + 2.5 * H, "target_c": 53.2, "reason": "after_use"}


def test_without_time_for_a_run_the_regular_reheat_is_next():
    args = _full()
    args["schedule"]["reheats"][0]["time_s"] = 11 * H
    out = dhw_comfort.plan(**args)
    assert out["next"] == {"start_ts": NOW + 3 * H, "target_c": 53.2, "reason": "schedule"}


def test_a_tank_with_room_for_heat_is_still_reheated_now():
    assert dhw_comfort.plan(**{**_full(), "tank_c": 48.1})["next"]["start_ts"] == NOW


# --- "Find the best time" ---

def _preview(**over):
    base = dict(now=0.0, tank_c=53.5, litres=230.0, loss_kph=0.15, max_c=53.2, draws=[(5.5 * H, 6.3)],
                native_ts=19.5 * H, cop_at=lambda _: 3.2, spare_kw={}, look_ahead=True)
    return dhw_extra.preview(**{**base, **over})


def test_a_full_tank_gets_a_plan_after_the_expected_use():
    out = _preview()
    assert (out["state"], out["reason"], out["start_ts"]) == ("preview", "after_use", 6 * H)
    assert out["target_c"] == 53.2 and out["ready_by_ts"] == 7 * H and out["partial"] is False
    assert out["cop"] == 3.2 and 1.5 < out["estimated_kwh"] < 2.5
    # A shower within the hour cannot be served by a reheat first, one after it can.
    assert _preview(draws=[(0.4 * H, 6.3)])["start_ts"] == 0.9 * H
    assert "cop" not in _preview(cop_at=lambda _: None)
    # The rest of the evening asks more than one full tank holds.
    assert _preview(draws=[(5.5 * H, 6.3), (9 * H, 12.0)])["partial"] is True


def test_an_empty_reserve_without_measured_loss_is_short_now():
    out = dhw_comfort.plan(**{**_full(), "tank_c": 40.5, "loss_kph": 0.0})
    assert out["status"] == "low" and out["next"]["reason"] == "reserve"
    assert dhw_comfort.runs_short(NOW, -0.1, 0.0, [], NOW + H) == (NOW, NOW)


def test_no_plan_is_named_when_a_reheat_adds_nothing():
    # No regular reheat known, none after the use, or too little used to reheat.
    assert _preview(native_ts=None, draws=[(5.5 * H, 6.3)])["reason"] == "tank_full"
    assert _preview(native_ts=6.5 * H)["reason"] == "tank_full"
    small = dict(tank_c=41.0, max_c=41.5, draws=[(5.5 * H, 0.6)], loss_kph=0.0)
    assert _preview(**small)["reason"] == "tank_full"
    level = dhw_comfort.MIN_USE_C + 1.05 * dhw_comfort.BUFFER_KWH / (dhw_extra.tank.kwh(1.0, 230) * dhw_comfort.USABLE_SHARE)
    assert _preview(tank_c=level, max_c=level + 0.2, loss_kph=0.0, draws=[(5.5 * H, 0.3)])["reason"] == "tank_full"


def test_a_queued_request_keeps_its_deadline():
    """Only the preview looks ahead: a request in the queue must not move past its deadline."""
    assert _preview(look_ahead=False)["reason"] == "target_limit"


# --- control waits for a tank that needs heat, not for a full one ---

def _defer(**step):
    return defer({}, {"tank_sample_ts": 100, "status": "low", "next": step}, 100, 21, 0.3, 3600, 1)


def test_a_full_tank_does_not_hold_back_a_heating_start():
    assert _defer(reason="after_use", start_ts=100 + 2 * H) is None
    assert _defer(reason="after_use", start_ts=200) == "protect_tank_reserve"     # the use is close
    assert _defer(reason="reserve", start_ts=100) == "protect_tank_reserve"


def test_smart_hot_water_waits_for_the_use():
    def review(**water):
        return decide(native(HOT), water={"status": "low", "tank_c": 53.5, **water})["decisions"][HOT]
    assert review(next={"reason": "after_use", "start_ts": 9000}) == "wait_for_use"
    assert review(next={"reason": "reserve"}) == review() == "preserve_reserve"


# --- the true reason ---

@pytest.mark.parametrize("holder", ["function_ports", "adapters"])
def test_another_dcm_function_is_not_an_unknown_writer(monkeypatch, holder):
    monkeypatch.setattr(native_standalone, "installation_source_identity", lambda *_: ("pump",))
    entry = NS(entry_id="one")
    room = {ROOM: object()}      # live: Room start/stop has an adapter, not a manual port
    runtime = NS(entry=entry, function_ports=room if holder == "function_ports" else {},
                 live=NS(adapters=room if holder == "adapters" else {}), water_binding="", reserved=True, current=lambda: True, anchor="",
                 hass=NS(config_entries=NS(async_entries=lambda _: [entry])))
    with pytest.raises(Blocked, match="^function_running$"):
        native_standalone.exclusive(runtime, NS(attributes={"controls": {}}), {"inputs": {}, "target": ""})


@pytest.mark.parametrize("mode,state", [("advise", "waiting"), ("off", "waiting"), ("act", "blocked")])
def test_advice_is_not_reported_as_blocked_control(monkeypatch, mode, state):
    def fails(*_):
        raise Blocked("competing_or_unknown_owner")
    monkeypatch.setattr(native_background, "check", fails)
    runtime = NS(provider=None, status={"requested_modes": {native_background.FEATURE: mode}})
    row = NS(autonomy="", phase="shadow", native=True)
    assert native_background.report(runtime, row, {})["state"] == state


async def test_moving_the_onecta_schedule_names_the_missing_reading(hass, monkeypatch):
    s = site(hass)

    def other_device(*args, **kwargs):
        raise Blocked("device_mismatch")

    monkeypatch.setattr(native_routes, "_bind", other_device)
    monkeypatch.setattr("custom_components.daikin_cycle_ml.native_pairing.review_candidates", lambda *_: [])
    with pytest.raises(Blocked, match="schedule_unconfirmed"):
        select(hass, s, item(s, HOT, strategy="move"))
    with pytest.raises(Blocked, match="device_mismatch"):
        select(hass, s, item(s, HOT, strategy="extra"))


def test_the_control_tab_explains_both_reasons():
    card = (FRONT / "dcm-planner-control.js").read_text(encoding="utf-8")
    assert card.count('"advice_only": "') == 6
    for reason in ("schedule_unconfirmed", "function_running"):
        assert card.count(f'"{reason}": "') == 6 and f'{reason}:"{reason}"' in card


# --- plain words in the function settings ---

def test_every_setting_choice_and_result_has_a_name():
    words = _words()
    form = (FRONT / "dcm-native-commission.js").read_text(encoding="utf-8")
    known = set(re.findall(r'"([a-z_]+)"', form.split("const everyday = ")[1].split("];")[0]))
    known |= {"target_temp", "deadband", "min_offset", "max_offset", "min_lwt", "max_lwt", "cooldown_hours",
              "quiet_hours", "backend_order", "follow_room_setpoint"}
    decisions = set(re.findall(r'decisions\[[A-Za-z]+\] = "([a-z_]+[a-z])"\n', Path(native_decisions.__file__).read_text(encoding="utf-8")))
    assert {"wait_for_use", "keep_schedule", "inside_deadband"} <= decisions
    # What can hold a function back, as sent to the form.
    package = Path(native_decisions.__file__).parent
    for file, pattern in (("native_routes.py", r'veto ?= ?"([a-z_]+)"'), ("native_prediction.py", r'return "([a-z_]+)"'),
                          ("native_fleet.py", r'return c\.veto or "([a-z_]+)"'), ("native_profiles.py", r'^ +reason = "([a-z_]+)"')):
        found = set(re.findall(pattern, (package / file).read_text(encoding="utf-8"), re.M))
        assert found, file
        decisions |= found
    for language in LANGUAGES:
        assert all(set(words[group]) == LANGUAGES for group in ("fields", "options", "codes"))
        for feature in CATALOG:
            for name, spec in fields(feature).items():
                assert name in known or words["fields"][language].get(name), (language, name)
                for choice in spec.choices if name != "backend_order" else ():
                    assert words["options"][language].get(choice), (language, name, choice)
        assert not decisions - set(words["codes"][language])


def test_a_function_has_one_name_everywhere():
    control = (FRONT / "dcm-planner-control.js").read_text(encoding="utf-8")
    form = (FRONT / "dcm-native-commission.js").read_text(encoding="utf-8")
    names = [json.loads(row) for row in re.findall(r'names: (\{"room_temp.*?\})', control)]
    order = re.findall(r'"([a-z0-9_]+)"', form.split("const list = [")[1].split("];")[0])
    block = form.split("  const names = {\n")[1].split("  };\n")[0]
    for row, language in zip(names, ("en", "pl", "nl", "fr", "it", "de"), strict=True):
        listed = json.loads(re.search(rf"^    {language}: (\[.*\]),$", block, re.M)[1])
        assert listed == [row[key] for key in order]
        assert f'    {language}: ["{row["damped_lwt_comfort_trim"]}", ' in form


# --- the card ---

async def test_header_hot_water_and_savings(hass, monkeypatch):
    base = await _states(hass, monkeypatch)
    ids = {v["translation_key"]: k for k, v in base["entities"].items()}
    base["states"][ids["dhw_usage"]].update(state="0")
    usage = base["states"][ids["dhw_usage"]]["attributes"]
    usage["comfort_plan"] = {
        "mode": "advice", "estimated": True, "status": "low", "reason": "reserve_low", "heating": False,
        "as_of": NOON, "tank_sample_ts": NOON, "tank_c": 53.5, "until_ts": NOON + 5 * H, "reserve_level": "high",
        "next": {"start_ts": NOON + 5.5 * H, "target_c": 53.2, "reason": "after_use"}}
    usage["observed_reheats"] = [{"first_ts": NOON - s, "last_ts": NOON - s + 60, "auxiliary": s == 2000}
                                 for s in (9000, 3000, 2000)]
    plan = next(k for k, s in base["states"].items() if s["attributes"].get("house") and "actions" in s["attributes"])
    attrs = base["states"][plan]["attributes"]
    attrs["runs"] = [{"start": NOON - 5000, "end": NOON - 1500, "mode": "dhw"}, {"start": NOON - 1500, "end": NOON, "mode": "heating"}]
    attrs["house"].update(ok=True, saving_cost=0.034)
    attrs.update(actions=[{"kind": "mild", "start": NOON, "end": NOON + H, "turnover_c": 8.4}], next=None)
    shifted = deepcopy(base)
    shifted["states"][plan]["attributes"]["actions"] = [
        {"kind": "preheat", "start": NOON + H, "end": NOON + 2 * H, "planned": NOON + H}]
    out = _node({name: {**case, "lang": "en", "clock": _clock(base)}
                 for name, case in (("idle", base), ("shifted", shifted))})["cases"]
    water = out["idle"]["html"]["water"]
    assert water.count("data-card-settings") == water.count("dp-hd") and 'aria-label="Settings"' in water.split("</button>")[0]
    text = _text(water)
    assert "Enough for now" in text and "It may run short from" in text and "Low reserve" not in text
    assert "After the expected use" in text and "Protecting your reserve" not in text
    # Two pieces belong to the measured run, one earlier moment does not.
    assert water.count('class="hw-observed-bar"') == 2
    assert text.count("Heating with electric backup observed") == 1
    assert "€0.03" not in _text(out["idle"]["html"]["savings"])
    assert "€0.03" in _text(out["shifted"]["html"]["savings"])
