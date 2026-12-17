"""NC3 manual thermostat and turnover comparisons, hybrid field and learning vetoes."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.engine.native_feature_inventory import inventory
from custom_components.daikin_cycle_ml.engine.native_heat_plan import curve_difference, room_advice
from tests import test_574_blueprints as bp
from tests.test_1086_nc4_plan import FRAME, GUARD, ROOM


def test_hybrid_main_zone_curve_is_a_read_only_comparison():
    states = json.loads(Path("tests/fixtures/p1p2/evlq08cv3_hybrid_hc.json").read_text())["states"]
    measured = []
    for index in range(4):
        [row] = [v for k, v in states.items() if k.startswith(f"sensor.hc_fieldsettings_1_0{index}_")
                 and "_heating_main_wd_curve_" in k]
        assert row["unit"] == "°C"
        measured.append(float(row["state"]))
    values = tuple(measured)
    path = "daikin_cycle_ml/p1p2_curve_sync.yaml"
    raw = (Path("blueprints/script") / path).read_bytes()

    def compare(frame=FRAME, verified=True, sample=values, **inputs):
        copy = inventory("one", "script.sync", path, raw, True, inputs).associate("one", "main", frozenset())
        assert copy.effective == "off"
        return curve_difference(copy, frame, 0, measured=sample, verified=verified)

    assert values == (-10, 15, 33, 25)
    assert compare() == ("low_amb_lwt",)
    assert compare(low_amb_lwt=33) == ()
    assert compare(sample=values[:3]) is None and compare(force_unit_type=True) is None
    assert compare(verified=False) is None and compare(replace(FRAME, zone="second")) is None
    assert compare(replace(FRAME, learning=True)) is None
    assert compare(sample=(15, -10, 33, 25)) is None


@pytest.mark.parametrize("role", ["room", "turnover"])
@pytest.mark.parametrize("elapsed", [5, 120])
async def test_manual_room_decision_matches_installed_dwell_and_temperature(hass, tmp_path, freezer, role, elapsed):
    freezer.move_to("2026-12-10 09:01:15")
    frame = replace(FRAME, room_c=21.8, outdoor_c=11, elapsed_minutes=elapsed)
    if role == "room":
        hass.states.async_set("climate.hp_room", "heat")
        control, item, name = bp.ROOM_CTL, ROOM, bp.ROOM
        command, predicted = "climate.set_hvac_mode", "consider_stop"
    else:
        hass.states.async_set("select.hc_quiet_quiet_mode", "Always off")
        hass.states.async_set("number.hc_bridge_write_budget", "90")
        control = bp._ctl(backends=["p1p2"], p1p2={
            "quiet_mode": "select.hc_quiet_quiet_mode", "write_budget": "number.hc_bridge_write_budget"})
        item, name = GUARD, bp.GUARD
        command, predicted = "select.select_option", "turnover_risk"
    attrs = bp._automation_attrs(controls=control, automation={"room_c": frame.room_c, "outdoor_c": frame.outdoor_c})
    calls = await bp._setup(hass, tmp_path, name, {"house_settings": False}, attrs)
    try:
        freezer.tick(elapsed * 60)
        await bp._run(hass)
        decision = room_advice(frame, (item,), 0)
        assert decision == (predicted if elapsed >= 60 else "keep_native")
        assert bool(calls[command]) == (decision == predicted)
        assert room_advice(replace(frame, defrost=True), (item,), 0) == "keep_native"
        assert room_advice(replace(frame, learning=True), (item,), 0) == "keep_native"
    finally:
        await bp._stop(hass)
