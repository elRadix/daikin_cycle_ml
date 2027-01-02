"""#2030: hot water switched off on the heat pump. DCM moves and sets nothing, and says so once."""
import datetime as dt
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.core import State
from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml import native_routes
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
from custom_components.daikin_cycle_ml.engine import dhw_tank as dt_
from custom_components.daikin_cycle_ml.engine.native_notification_format import render_notification
from tests.test_1086_fleet import HOT, make
from tests.test_1433_native_notification_center import FUNCTION, NOW, _runtime
from tests.test_1735_small_uses import DAY, _usage
from tests.test_1957_follow_advice import RUN, tank  # noqa: F401
from tests.test_1614_tank_target import heat_pump  # noqa: F401


async def test_only_a_fresh_off_from_onecta_pauses(hass, freezer, monkeypatch):
    freezer.move_to(dt.datetime.fromtimestamp(DAY[-1][0], dt.UTC))
    heater = er.async_get(hass).async_get_or_create("water_heater", "daikin_onecta", "gw_dhw").entity_id
    monkeypatch.setattr(DhwUsage, "_onecta_entity", lambda self: heater)

    def read(state, **attrs):
        if state is not None:
            hass.states.async_set(heater, state, attrs)
        usage = _usage(hass, DAY)
        return usage["water_off"], usage["pause_reason"]

    assert read(None) == (None, None)
    assert read("heat_pump") == (False, None)
    assert read("off") == (True, "off")
    assert read("off", restored=True) == (None, None)
    assert read("unavailable") == (None, None)
    freezer.move_to(dt.datetime.fromtimestamp(DAY[-1][0] - 4501, dt.UTC))       # two polls missed: an old "off" proves nothing
    hass.states.async_set(heater, "off")
    assert read(None) == (None, None)


async def test_off_is_seen_on_a_holiday_and_without_samples(hass, monkeypatch):
    monkeypatch.setattr(DhwUsage, "water_off", lambda self, now: True)
    away = _usage(hass, [(ts, temp, flags | dt_.HOLIDAY) for ts, temp, flags in DAY])
    assert (away["water_off"], away["pause_reason"]) == (True, "holiday")
    usage = DhwUsage(hass, SimpleNamespace(entry=None, source_entity="sensor.tank", data=None, options={}, dhw_schedule={}))
    usage.refresh(DAY[-1][0])
    empty = usage.coordinator.dhw_usage
    assert (empty["reason"], empty["water_off"], empty["pause_reason"]) == ("no_tank", True, "off")


async def test_no_move_and_no_schedule_write_for_it(hass, tmp_path):
    site = await make(hass, tmp_path, HOT)
    off = SimpleNamespace(water_off=lambda now: True)
    for usage in ({"pause_reason": "off"}, {"pause_reason": "holiday"}, {"pause_reason": None}, {}):     # also a holiday and no samples yet
        found = native_routes.window(site.item, site.live.conditions, {}, State("number.water", "51", {"min": 30, "max": 60}),
                                     site.now, 100, SimpleNamespace(dhw_usage=usage, dhw_schedule={}, dhw_tank=off))
        assert found.veto == "dhw_off" and not found.reserve_clear and not found.restore_schedule


@pytest.mark.parametrize("off", [None, False, True])
@pytest.mark.parametrize("published", [None, "holiday"])
async def test_no_new_tank_temperature(tank, off, published, monkeypatch):  # noqa: F811
    await tank.follow.async_load()
    assert await tank.follow.turn(True, tank.found)
    sent = AsyncMock()
    monkeypatch.setattr(tank.follow, "_acquire", sent)
    tank.coordinator.dhw_usage["pause_reason"] = published
    tank.water_off = lambda now: off
    await tank.tick(tank.follow, RUN - 600)
    assert sent.await_count == (0 if off else 1)


def test_one_message_per_switch_off(hass, monkeypatch):
    center, runtime = _runtime(hass, monkeypatch)
    water = runtime.tracker.coordinator.dhw_usage = {}
    status = {"functions": {FUNCTION: "waiting_readback"}, "requested_modes": {FUNCTION: "act"}}

    def scan(off, **change):
        water.update(water_off=off, pause_reason="holiday")         # a holiday does not hide it
        center.observe({**status, **change}, {}, NOW)
        return sum(row.get("reason") == "dhw_off" for row in center.view())

    assert scan(True, requested_modes={FUNCTION: "advise"}) == 0
    assert scan(True) == scan(True) == 1            # also while DCM still holds a moved run
    assert center._seen()["withheld"] == {"hot_water": "dhw_off"}       # kept over a restart
    assert scan(None) == scan(True) == 1            # Onecta away for a moment is not "on again"
    assert scan(False) == 1
    assert scan(True) == 2


@pytest.mark.parametrize(("lang", "words"), [("en", "Hot water is off"), ("nl", "Warm water staat uit"), ("fr", "L’eau chaude est arrêtée"),
                                             ("it", "L’acqua calda è spenta"), ("de", "Warmwasser ist"), ("pl", "CWU jest wyłączona")])
def test_the_message_names_the_cause(lang, words):
    _, text = render_notification(language=lang, category="act", status="blocked", model="EPRA12EAV3", observed_at=NOW,
                                  tz=dt.UTC, feature=FUNCTION, reason="dhw_off")
    assert words in text and "Onecta" in text
