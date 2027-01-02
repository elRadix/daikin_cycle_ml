"""#2043: Saver, Optimal and Plenty under Automatic: how much reserve the tank keeps."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import MagicMock

import pytest
import voluptuous as vol

from custom_components.daikin_cycle_ml import dhw_follow as df
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
from custom_components.daikin_cycle_ml.engine import dhw_learned, dhw_stock
from tests.test_1614_tank_target import heat_pump  # noqa: F401
from tests.test_1957_follow_advice import DAY, RUN, Tank, tank  # noqa: F401


def _week(chosen: str | None, kwh: float, *, maximum: float = 58.0, adaptive: float = 0.0) -> dict[str, Any]:
    """The first run of a week in which every day takes ``kwh``, and a busy day 1.5 kWh more."""
    day = {"days": 8, "kwh_day": kwh, "kwh_high": kwh + 1.5, "slots": [{"slot": 40, "kwh_draw": kwh, "p": 1.0}]}
    profile = {"ready": True, "weekdays": {d: day for d in dhw_learned.schedule_model.WEEKDAYS},
               **({"adaptive_reserve_kwh": adaptive} if adaptive else {})}
    schedule = {"reheats": [{"weekday": "daily", "time_s": 12 * 3600}],
                "legionella": {"status": "ok", "last_hot_ts": RUN - DAY, "scheduled": {"enabled": 1, "interval": 7, "start_hour": 3, "duration_min": 40}}}
    return dhw_learned._week(RUN, dt.UTC, schedule, profile, dhw_stock.of(300, None), 0.1, maximum, chosen)[0]


def test_the_reserve_of_each_profile() -> None:
    saver, optimal, plenty = (_week(chosen, 0.5) for chosen in dhw_learned.PROFILES)
    assert optimal == _week(None, 0.5)                      # without a choice nothing changes
    assert [(row["reserve_kwh"], row["target_c"]) for row in (saver, optimal, plenty)] == [(1.0, 49), (1.5, 51), (2.25, 53)]
    assert _week("saver", 0.5, adaptive=2.0)["reserve_kwh"] == 1.0 and _week("plenty", 0.5, adaptive=2.0)["reserve_kwh"] == 3.0


def test_saver_stays_at_fifty_degrees_and_can_still_move() -> None:
    assert _week("optimal", 9.0)["best_c"] == 58.0          # more than one tank holds
    assert (_week("saver", 9.0)["target_c"], "short" in _week("saver", 9.0)) == (50.0, False)
    assert _week("saver", 9.0, maximum=48.0)["best_c"] == 48.0


async def test_the_start_temperature_and_the_limit(tank: Any) -> None:  # noqa: F811
    await tank.follow.async_load()
    tank.follow.days.clear()
    tank.follow.learn([{"reheat_ts": RUN, "target_c": None}, {"reheat_ts": RUN + DAY, "target_c": 57}], RUN - DAY)
    usage = tank.coordinator.dhw_usage
    assert not await tank.follow.choose_profile("saver") and "profile" not in tank.follow.state       # only under Automatic
    assert await tank.follow.turn(True, tank.found)

    def shown() -> list[float]:
        said = tank.follow.public(tank.found, RUN - 600)
        assert said["next"]["c"] == said["runs"][0]["c"] and said["next"]["learned"] is False
        return [said["profile"], *(row["c"] for row in said["runs"])]

    assert shown() == [None, 51, 57]                        # never chosen: the own setting stays while DCM learns
    for chosen, unknown, known in (("saver", 47, 47), ("optimal", 50, 50), ("plenty", 51, 55)):
        usage.pop("hp_max_proven_tank_c", None)
        assert await tank.follow.choose_profile(chosen)
        assert shown()[:2] == [chosen, unknown]             # the limit of the heat pump is not known: not above the own setting
        usage["hp_max_tank_c"] = usage["hp_max_proven_tank_c"] = 56.4
        assert shown() == [chosen, known, 50 if chosen == "saver" else 56]  # #2042: learned 57, proven 56.4
    usage["hp_max_tank_c"] = usage["hp_max_proven_tank_c"] = 52.6
    assert shown()[1] == 52
    tank.follow._hygiene = lambda *_: "due"                 # too long not hot: the own setting, whatever the profile
    assert tank.follow.public(tank.found, RUN - 600)["next"]["c"] == 51


async def test_sun_heats_further_than_the_limit_of_saver(tank: Any) -> None:  # noqa: F811
    await tank.follow.async_load()
    assert await tank.follow.turn(True, tank.found) and await tank.follow.choose_profile("saver")
    tank.coordinator.dhw_usage.update(hp_max_tank_c=57.0, hp_max_proven_tank_c=57.0, litres=230)
    tank.follow._solar_authority = lambda: "ready"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(df, "spare_kwh", lambda *_: 6.0)
        assert tank.follow._sun(tank.found, 50.0, RUN, RUN - 600, 0.0) == 57.0


async def test_the_choice_is_sent_and_survives(tank: Any) -> None:  # noqa: F811
    from tests.test_1957_follow_advice import async_mock_service
    await tank.follow.async_load()
    calls = async_mock_service(tank.hass, "water_heater", "set_temperature")
    tank.found.update(route="onecta", entity="water_heater.tank")
    tank.hass.states.async_set("water_heater.tank", "on", {"temperature": 51.0})
    tank.follow.days.clear()
    assert await tank.follow.turn(True, tank.found) and await tank.follow.choose_profile("saver")
    await tank.follow.async_tick(RUN - 1800)
    await tank.follow.async_tick(RUN - 1740)
    assert [c.data["temperature"] for c in calls] == [47.0]                # once per run
    epoch = tank.follow.state["profile_epoch"]
    assert isinstance(epoch, str) and epoch
    again = df.Follow(tank)
    await again.async_load()
    assert again.profile == "saver" and again.state["profile_epoch"] == epoch
    assert await again.turn(False, tank.found) and again.profile is None   # kept, but it does nothing
    assert await again.turn(True, {**tank.found, "by": "set"}) and again.profile == "saver"
    again.state["profile"] = "other"
    assert again.profile is None


async def test_the_command_of_the_planner(tank: Any) -> None:  # noqa: F811
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    entry, connection, tank.relearn = MockConfigEntry(domain="daikin_cycle_ml"), MagicMock(), MagicMock()
    entry.add_to_hass(tank.hass)
    entry.runtime_data = NS(dhw_tank=tank)
    message = {"id": 1, "type": df.COMMAND, "entry_id": entry.entry_id}

    async def send(**more: Any) -> bool:
        connection.reset_mock()
        await df.tank_follow.__wrapped__(tank.hass, connection, {**message, **more})
        return not connection.send_error.called

    assert not await send(on=True, profile="saver")         # Automatic is off
    assert await send(on=True) and not tank.relearn.called
    assert await send(on=True, profile="saver") and tank.follow.profile == "saver" and tank.relearn.call_count == 1
    assert not await send(on=False, profile="plenty") and tank.follow.profile == "saver"
    assert await send(on=False) and tank.relearn.call_count == 2
    with pytest.raises(vol.Invalid):
        df.tank_follow._ws_schema({**message, "on": True, "profile": "hottest"})


def test_another_profile_counts_at_once() -> None:
    site: Any = NS(coordinator=NS(dhw_usage=None, async_update_listeners=MagicMock()), _refresh_window=MagicMock())
    DhwUsage.relearn(site)
    assert not site._refresh_window.called
    site.coordinator.dhw_usage = {"comfort_plan": {}}
    DhwUsage.relearn(site)
    assert site._refresh_window.called and site.coordinator.async_update_listeners.called
