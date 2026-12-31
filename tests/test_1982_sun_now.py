"""Solar boost needs no judged forecast, but measures the solar power to spare right before it starts (#1982)."""
from __future__ import annotations

import time
from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml import solar_now
from custom_components.daikin_cycle_ml.engine import solar_boost as sb
from custom_components.daikin_cycle_ml.native_profiles import SUN
from custom_components.daikin_cycle_ml.solar_now import shines
from tests import test_652_planner_card as card
from tests.test_1006_planner_control import CONTROL
from tests.test_1086_live_provider import blueprint, pilot, real_reload  # noqa: F401
from tests.test_1474_control import blocked_case
from tests.test_1553_offset_by_p1p2 import authorize, unit  # noqa: F401

H, T0 = 3600.0, 1_700_000_000.0
PLAN = dict(ok=True, start=T0, end=T0 + 2 * H, boost_kwh=2.0,
            rows=[dict(ts=T0 - H, battery=9.0), dict(ts=T0, battery=2.0), dict(ts=T0 + H, battery=0.0)])


def test_the_start_needs_the_sun_for_the_boost_and_for_the_battery():
    assert sb.start_kw(PLAN) == 1.0                         # half of 4 kWh in 2 hours
    assert sb.start_kw(dict(PLAN, start=T0 + H)) == 1.0     # half of 2 kWh in 1 hour
    assert sb.start_kw(dict(PLAN, boost_kwh=.5, rows=[])) == .5
    assert sb.start_kw({"ok": False}) is sb.start_kw({}) is None


@pytest.fixture
def home(hass):
    lines = {"solar": {"entities": ["sensor.pv"]}, "grid": {"imports": ["sensor.buy"], "exports": ["sensor.sell"]},
             "battery": {"ins": ["sensor.charge"], "outs": ["sensor.discharge"]}}
    c = NS(hass=hass, entry=NS(entry_id="one"), energy_setup={"lines": lines}, solar_plan={"plan": PLAN})

    def show(unit="kWh", **values):
        for name, value in {**dict(buy=5, sell=5, charge=5, discharge=5), **values}.items():
            hass.states.async_set("sensor." + name, value, {"unit_of_measurement": unit})
    return NS(c=c, show=show, at=lambda s: shines(c, T0 + s), kw=lambda s: solar_now.spare_kw(c, T0 + s))


@pytest.mark.parametrize("after,kw", [
    (dict(sell=5.25), 1.5), (dict(charge=5.25), 1.5), (dict(sell=5.05), .3), ({}, 0),
    (dict(charge=5.5, buy=5.5), 0),                 # the battery charges from the grid
    (dict(sell=5.25, discharge=5.25), 0),           # the battery is sold
])
async def test_the_meters_decide(home, after, kw):
    home.show()
    assert not home.at(0) and home.kw(5) is None
    home.show(**after)
    assert not home.at(590)                         # too short to tell
    assert home.kw(600) == pytest.approx(kw) and home.at(600) is (kw >= 1)


async def test_without_a_usable_reading_there_is_no_start(hass, home):
    home.show(unit="Wh", sell=5000)
    home.at(0)
    home.show(unit="Wh", sell=5250)
    assert home.at(600)
    hass.states.async_set("sensor.charge", "unavailable", {"unit_of_measurement": "Wh"})
    assert not home.at(601)
    hass.states.async_set("sensor.charge", "odd", {"unit_of_measurement": "Wh"})
    assert not home.at(602)
    hass.states.async_set("sensor.charge", "4", {"unit_of_measurement": "Wh"})
    assert not home.at(603)                         # the counter of a new day
    hass.states.async_remove("sensor.charge")
    assert not home.at(604)
    home.show(unit="Wh", sell=5250)
    assert home.at(605)
    home.c.solar_plan = None
    assert not home.at(606)
    home.c.solar_plan = {"plan": PLAN}
    assert not home.at(4 * H)                       # the old readings say nothing any more
    home.c.energy_setup["lines"].update(grid={}, battery={})
    assert not home.at(4 * H + 600) and not home.at(4 * H + 1200)     # nothing that shows a surplus


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_it_waits_for_the_sun_starts_in_the_same_window_and_then_keeps_going(hass, unit, monkeypatch):  # noqa: F811
    s = unit
    sun = NS(on=False)
    monkeypatch.setattr(solar_now, "shines", lambda *_: sun.on)
    with pytest.raises(AssertionError, match="waiting_for_sun"):
        await authorize(s)
    assert not s.calls and s.runtime.status["function_modes"][SUN] == "act"       # in charge, and it says why it waits
    sun.on = True
    await s.scan(0, 0)
    assert len(s.calls) == 1
    sun.on = False
    hass.states.async_set(s.offset, s.calls[0].data["value"], hass.states.get(s.offset).attributes)
    for _ in range(3):
        await s.scan(s.calls[0].data["value"], s.calls[0].data["value"])
    assert len(s.calls) == 1 and time.time() < s.auto["solar_boost"]["boost"]["end"]


def test_the_planner_says_that_it_waits_for_the_sun(monkeypatch):
    monkeypatch.setattr(card, "TABS", ("control",))
    cases = {}
    for lang in card.LANGS:
        cases[lang] = blocked_case("unverified_source", lang)
        cases[lang]["states"][CONTROL]["attributes"]["native_control"].update(
            functions={SUN: "waiting_for_sun"}, requested_modes={SUN: "act"}, function_modes={SUN: "act"},
            function_backends={SUN: "onecta"}, function_progress={})
    rows = {lang: out["html"]["control"].split(f'data-pc-feature="{SUN}"')[1].split("</li>")[0]
            for lang, out in card._node(cases)["cases"].items()}
    assert "Waiting for a sunny moment" in rows["en"] and "Wacht op een zonnig moment" in rows["nl"]
