"""#596 PR 2: the comfort trim follows the forecast advice (opt-in).

"follow" (option or the card's **Let the trim follow it**) publishes the
advice under ``recommended_lwt_trim``; the damped LWT comfort trim
blueprint (1.2.1) steps the way it points (a change from the water
temperature now, 1 K per cooldown) within its limits, cooldown and blocks,
never against a room that is off by more than the deadband, uses its room
rule while the advice is unknown and reports the source of every step."""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import voluptuous as vol

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml import card_setup, control
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from custom_components.daikin_cycle_ml.engine import lwt_trim_forecast as lt
from custom_components.daikin_cycle_ml.engine.blueprint_tuning import BLUEPRINT_VERSIONS
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup as _setup_entry
from tests.test_574_blueprints import HASS, TRIM, _automation_attrs, _run, _setup, _stop, _vals
from tests.test_574_control_card import _node
from tests.test_596_lwt_trim_card import BROWSER, CLICKS, LANGS, SHOTS, _states, _with
from tests.test_596_lwt_trim_forecast import _inp
from tests.test_596_lwt_trim_integration import _eid, _refresh, _report
from tests.test_efficiency_native_card import FRONT, ORDER, _text
from tests.test_efficiency_native_card import _run as _run_card
from tests.test_native_cards_responsive import _playwright

FOLLOW = {"compressor_rps_threshold": 3, "heating_system": "underfloor", "lwt_trim_forecast": "follow"}
ADV = "sensor.dcm_trim"
OFFSET = "number.hp_leaving_water_offset"


@pytest.fixture(autouse=True)
def _clear_cache(request: pytest.FixtureRequest) -> None:
    bs._cache.clear()
    if "freezer" in request.fixturenames:
        # Off the blueprint's 10-minute trigger: on the real clock it can fire during setup.
        request.getfixturevalue("freezer").move_to("2026-01-15T12:01:15+00:00")


# ---------- the integration ----------

async def test_follow_publishes_the_advice_under_its_own_key(hass: HomeAssistant) -> None:
    entry = await _setup_entry(hass, FOLLOW)
    c = entry.runtime_data
    emap = bs.entity_map(hass, entry.entry_id)["sensor"]
    assert emap["recommended_lwt_trim"] == _eid(hass, entry, "recommended_lwt_trim")
    assert "recommended_lwt_trim_shadow" not in emap
    adv = c.lwt_trim_advice
    assert adv["mode"] == "follow" and adv["shadow"] is False and adv["enabled"] is True
    now = time.time()
    cold = _inp(now, temp=lambda i: 3.0 - 0.8 * i)
    with patch.object(type(c), "_lwt_trim_inputs", lambda self, t: cold):
        c._lwt_trim_state = lt.new_state()
        assert c.lwt_trim_advice["state"] is None                       # first pass
        c._lwt_trim_state["eval_ts"] = 0.0
        val = c.lwt_trim_advice["state"]
        await _report(hass, old=0, new=1, source="advice")
        await _report(hass, old=1, new=2, source="room")
        await _report(hass, old=2, new=1)                               # an older blueprint: no source
        await _refresh(hass, entry)
    tracker = control.tracker_of(c)
    rows = tracker.state["shadow"]
    assert [r.get("source") for r in rows] == ["advice", "room", None] and rows[0]["advice"] == val
    acts = tracker.state["controllers"]["automation.trim"]["actions"]
    assert [a.get("source") for a in acts] == ["advice", "room", None]
    ctl = hass.states.get(_eid(hass, entry, "control")).attributes
    assert ctl["shadow"]["followed"] == 1 and ctl["controllers"]["automation.trim"]["advice"]["mode"] == "follow"
    with pytest.raises(vol.Invalid):
        control.SCHEMA_REPORT({"automation": "automation.trim", "blueprint": "x", "source": "guess"})


async def test_off_and_advise_keep_the_shadow_key(hass: HomeAssistant) -> None:
    entry = await _setup_entry(hass, {**FOLLOW, "lwt_trim_forecast": "advise"})
    assert "recommended_lwt_trim_shadow" in bs.entity_map(hass, entry.entry_id)["sensor"]
    assert entry.runtime_data.lwt_trim_advice["mode"] == "advise"
    assert bs.entity_map(hass, "no-such-entry") == {"sensor": {}, "binary_sensor": {}}


def test_follow_is_a_card_setting_and_logged() -> None:
    assert card_setup.FIELDS["lwt_trim_forecast"]["opts"] == ["off", "advise", "follow"]
    st = ct.new_state()
    ct.record_shadow(st, now=1.0, old=0, new=1, advice=1, room_error_k=0.1, source="advice")
    assert st["shadow"][0]["source"] == "advice"
    assert ct.shadow_summary(st, 2.0)["followed"] == 1


# ---------- the blueprint ----------

def _attrs(advice: bool = True, **auto: Any) -> dict[str, Any]:
    a = _automation_attrs(automation=auto)
    if advice:
        a["entity_map"]["sensor"]["recommended_lwt_trim"] = ADV
    return a


@HASS
async def test_trim_steps_the_way_the_advice_points(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set(OFFSET, "2")
    hass.states.async_set(ADV, "-2")                       # sunny afternoon ahead: 2 K lower than now
    freezer.tick(7200)
    # the room is on its target (within the deadband): the advice decides
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 0.5}, _attrs(room_c=21.1))
    await _run(hass)
    assert _vals(calls["number.set_value"], "value") == [1]           # one step down from 2
    rep = calls["daikin_cycle_ml.report_action"][0].data
    assert rep["source"] == "advice" and rep["version"] == BLUEPRINT_VERSIONS["damped_lwt_comfort_trim"] and (rep["old"], rep["new"]) == (2, 1)
    assert "forecast advice -2 K" in rep["reason"]
    await _stop(hass)


@HASS
async def test_advice_never_steps_against_the_room(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set(OFFSET, "0")
    hass.states.async_set(ADV, "-2")
    freezer.tick(7200)
    # the room is 1 K cold: a lower water temperature would make it colder
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 0.5}, _attrs(room_c=20.0))
    await _run(hass)
    assert _vals(calls["number.set_value"], "value") == [1]           # the room rule: up
    assert calls["daikin_cycle_ml.report_action"][0].data["source"] == "room"
    await _stop(hass)


@HASS
async def test_prod_replay_warm_room_never_steps_up(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    """prod-1, v1.37.0 (2026-12-05 21:20): offset -3, advice -2 (a change),
    room 22.05 °C for a 21.5 °C target. 1.2.0 read the advice as the offset
    to reach and stepped up to -2 (warmer water in a warm room)."""
    hass.states.async_set(OFFSET, "-3")
    hass.states.async_set(ADV, "-2")
    freezer.tick(7200)
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 3, "target_temp": 21.5}, _attrs(room_c=22.05, outdoor_c=4.8))
    await _run(hass)
    assert not calls["number.set_value"]                              # at its lowest offset: holds
    hass.states.async_set(OFFSET, "-2")
    hass.states.async_set(ADV, "-1")                                  # after the step, the advice of 23:00
    freezer.tick(4 * 3600)
    await _run(hass)
    assert _vals(calls["number.set_value"], "value") == [-3]          # down, never up
    await _stop(hass)


@HASS
async def test_trim_falls_back_to_the_room_rule(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set(OFFSET, "0")
    hass.states.async_set(ADV, "unknown")
    freezer.tick(7200)
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 0.5}, _attrs(room_c=20.0))
    await _run(hass)
    assert _vals(calls["number.set_value"], "value") == [1]           # room 1 K cold: up
    rep = calls["daikin_cycle_ml.report_action"][0].data
    assert rep["source"] == "room" and "forecast advice" not in rep["reason"]
    await _stop(hass)


@HASS
async def test_follow_input_off_keeps_the_room_rule(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    # Keep HA clock off the blueprint /2-minute scheduled trigger while mounting the test.
    freezer.move_to("2026-01-15T12:01:15+00:00")
    hass.states.async_set(OFFSET, "0")
    hass.states.async_set(ADV, "-2")
    freezer.tick(7200)
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 0.5, "follow_advice": False}, _attrs(room_c=20.0))
    await _run(hass)
    assert _vals(calls["number.set_value"], "value") == [1]
    assert calls["daikin_cycle_ml.report_action"][0].data["source"] == "room"
    await _stop(hass)


@HASS
async def test_advice_of_zero_holds(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set(OFFSET, "1")
    hass.states.async_set(ADV, "0")                                   # the water is right for what comes
    freezer.tick(7200)
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 0.5}, _attrs(room_c=20.0))
    await _run(hass)
    assert not calls["number.set_value"]                              # the room rule is not used
    await _stop(hass)


@HASS
async def test_limits_cooldown_and_blocks_still_hold(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set(OFFSET, "1")
    hass.states.async_set(ADV, "3")
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 0.5, "max_offset": 1}, _attrs())
    await _run(hass)
    assert not calls["number.set_value"]                              # changed just now: cooldown
    freezer.tick(7200)
    await _run(hass)
    assert not calls["number.set_value"]                              # at its highest offset
    await _stop(hass)


@HASS
async def test_blocked_trim_does_not_follow(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set(OFFSET, "0")
    hass.states.async_set(ADV, "2")
    freezer.tick(7200)
    attrs = _attrs()
    attrs["automation"]["blocked"] = ["automation.bp"]
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 0.5}, attrs)
    await _run(hass)
    assert not calls["number.set_value"] and not calls["daikin_cycle_ml.report_action"]
    await _stop(hass)


@HASS
async def test_espaltherma_reports_the_source(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("number.esp_lwt", "29")          # curve base 29 °C at 5 °C outdoor: offset 0
    hass.states.async_set(ADV, "2")
    freezer.tick(7200)
    attrs = _attrs()
    attrs["controls"] = {"backends": ["espaltherma_v2"], "onecta": {}, "p1p2": {}, "espaltherma_v2": {}, "offset_range_k": 10.0}
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 0.5, "esp_target_entity": "number.esp_lwt",
                                                "esp_working_memory": True}, attrs)
    await _run(hass)
    reps = calls["daikin_cycle_ml.report_action"]
    assert reps and reps[0].data["source"] == "advice" and reps[0].data["new"] == 1
    await _stop(hass)


# ---------- the card ----------

@pytest.mark.skipif(not _playwright(), reason="node / playwright not installed")
@pytest.mark.timeout(600)
async def test_card_follow_mode(hass: HomeAssistant) -> None:
    st = await _states(hass)                                # real integration states (advise)
    v, ctlst = st["value"], st["control"]
    fol = {**v, "attributes": {**v["attributes"], "mode": "follow", "shadow": False}}
    ctl = {**ctlst, "attributes": {**ctlst["attributes"],
                                   "shadow": {**ctlst["attributes"]["shadow"], "followed": 1}}}
    cases = {lang: _with(lang, fol, ctl) for lang in LANGS}
    cases["advise"] = _with("en", v, ctlst)
    html = {k: r["html"]["control"] for k, r in _run_card(cases)["cases"].items()}
    for k, h in html.items():
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", _text(h)), k
    en = _text(html["en"])
    assert "Following: the comfort trim steps the way this advice points" in en and "Shadow mode" not in en
    assert "Last 7 days: 1 of 2 trim steps followed the advice." in en
    assert 'data-fc-mode="follow"' in html["en"] and 'data-act="fc-on"' in html["en"] and "Advice only" in en
    assert 'data-act="fc-follow"' not in html["en"]
    adv = _text(html["advise"])
    assert "Let the trim follow it" in adv and 'data-act="fc-follow"' in html["advise"]
    words = {"nl": "Alleen advies", "fr": "Conseil seulement", "it": "Solo consiglio"}
    for lang, w in words.items():
        assert w in _text(html[lang]) and "Following" not in _text(html[lang]), lang
    js = CLICKS.replace("await P.control.click(card, el, 'fc-on');\n  card._ctlEntry = null;",
                        "await P.control.click(card, el, 'fc-follow');\n  card._ctlEntry = null;", 1)
    assert js != CLICKS
    r = _node(js, {"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "case": cases["en"]})
    assert r["calls"][0][2]["settings"] == {"lwt_trim_forecast": "follow"}
    SHOTS.mkdir(exist_ok=True)
    shots = {"en_follow": {**cases["en"], "click": True}, "dark_follow": {**cases["nl"], "dark": True}}
    br = _node(BROWSER, {"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "cases": shots, "shots": str(SHOTS)})
    for name, res in br.items():
        assert res["errors"] == [] and res["width"], (name, res)
    assert "Following" in br["en_follow"]["text"] and "Volgen" in br["dark_follow"]["text"]
    assert br["en_follow"]["calls"][0][2]["settings"] == {"lwt_trim_forecast": "advise"}     # Advice only
