"""A power limit blocks a schedule move or Solar boost only when the run does not fit in it (#1818).

The same for Cheap-hours preheat, once the use of the house is measured (#1843)."""
from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import pytest
from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml.native_actions import Conditions
from custom_components.daikin_cycle_ml.native_decisions import fits_limit
from custom_components.daikin_cycle_ml.native_planning import opportunities
from custom_components.daikin_cycle_ml.native_profiles import HOT, SUN
from custom_components.daikin_cycle_ml.native_routes import window
from tests.test_1086_live_provider import blueprint, real_reload  # noqa: F401
from tests.test_1086_nc4_plan import FRAME, HEAT, SOLAR, WATER
from tests.test_1553_offset_by_p1p2 import authorize
from tests.test_1553_offset_by_p1p2 import unit as offset_unit  # noqa: F401
from tests.test_1581_onecta_schedule import unit, until  # noqa: F401


def limited(kw):
    return {"house": {"cap": {"limit_kw": kw, "source": "option"}}}


@pytest.mark.parametrize(("day", "usual", "fits"), [
    ({}, None, True),                                       # no limit
    (limited(3.5), None, True), (limited(3.4), None, False),
    (limited(5.0), [None, .3, .9], True),
    (limited(5.0), [.3, 2.1], False),                       # a home that already uses much
])
def test_the_run_must_fit_on_top_of_the_house(day, usual, fits):
    solar = None if usual is None else {"base_load": {"workday": usual, "weekend": [None]}}
    assert fits_limit(day, solar) is fits


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("fits", [True, False])
async def test_the_schedule_moves_within_the_limit(hass, unit, fits):  # noqa: F811
    s = unit
    s.day.update(limited(5.0 if fits else 3.0))
    await s.allow()
    if fits:
        await until(s, ("holding",))
    else:
        assert "peak_limit" in {await s.scan(tick=20) for _ in range(4)}
        s.plan = False                                      # nothing to move: the limit is not the reason
        await s.coordinator.dhw_tank.async_judge_schedule()
        assert await s.scan(tick=20) == "idle"
    assert len(s.onecta.writes) == fits


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_solar_boost_runs_within_the_limit_and_stops_above_it(hass, offset_unit):  # noqa: F811
    s = offset_unit
    s.day.update(limited(5.0))
    up = await authorize(s)
    await s.scan(up, up)
    assert await s.scan(up, up) == "holding"
    s.day.update(limited(3.0))
    await s.scan(up, up)
    assert [c.data["value"] for c in s.calls] == [up, 0]
    await s.scan(0, 0)
    assert await s.scan(0, 0) == "peak_limit"


def test_a_preheat_needs_the_measured_use_of_the_house():
    """#1843: without it, 0.5 kW for the house is a guess."""
    assert fits_limit(limited(5.0), {"base_load": {"workday": [1.2]}}, measured=True)
    assert not fits_limit(limited(5.0), {"base_load": {"workday": [2.1]}}, measured=True)
    assert not fits_limit(limited(5.0), {}, measured=True) and not fits_limit(limited(5.0), None, measured=True)
    assert fits_limit({}, None, measured=True)              # no limit


async def test_the_advice_uses_the_limit_per_function(hass):
    hass.states.async_set("sensor.hp", "on", {"controls": {"onecta": {"lwt_offset": "number.hp_offset"}}, "automation": {
        "price_shift": {"want": "preheat", "window": {"start": 0, "end": 3600}},
        "solar_boost": {"want": True, "boost": {"start": 0, "end": 3600}}}})
    er.async_get(hass).async_get_or_create("number", "daikin_onecta", "hp_offset", suggested_object_id="hp_offset")
    hass.states.async_set("number.hp_offset", "0", {"min": -5, "max": 5})
    for clear in (True, False):
        found = opportunities(hass, {}, hass.states.get("sensor.hp"), (HEAT, SOLAR), battery_clear=True,
                              solar_clear=clear, price_clear=not clear)
        assert {k: v.peak_clear for k, v in found.items()} == {HEAT.instance: not clear, SOLAR.instance: clear}


def test_extra_hot_water_stays_blocked_by_any_limit():
    c = Conditions(FRAME, "onecta", "target", ("number.tank",), (48.,), day=limited(9.0), reserve_clear=True)
    out = window(WATER, c, {}, None, 0, 100, SimpleNamespace(dhw_usage={}))
    assert (out.veto, out.reserve_clear, out.slot) == ("peak_limit", False, None)


def test_the_card_names_the_limit_in_every_language():
    script = """
    const run = require("node:vm").runInThisContext, read = f => require("fs").readFileSync(f, "utf8");
    globalThis.window = globalThis;
    window.DaikinPlannerCardParts = { model: { esc: String }, render: {} };
    run(read(process.argv[1]));
    const help = window.DaikinPlannerCardParts.control.functionHelp;
    console.log(JSON.stringify(["en","nl","fr","it","de","pl"].map(l => help(l, "solar_boost", "peak_limit").next)));
    """
    card = "custom_components/daikin_cycle_ml/frontend/dcm-planner-control.js"
    result = subprocess.run(["node", "-e", script, card], text=True, capture_output=True, timeout=60, check=False)
    assert result.returncode == 0, result.stderr[-800:]
    told = json.loads(result.stdout)
    words = ("power limit", "piekgrens", "limite de puissance", "limite di potenza", "Leistungsgrenze", "limit mocy")
    assert all(word in line for word, line in zip(words, told, strict=True)), told
