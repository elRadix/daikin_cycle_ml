"""#1977: a night that is too cold stays so until the morning.

The outdoor sensor sits on the heat pump: it drops when the unit starts and recovers after it. The steps
below follow a real night (times moved), in which the night target came and went six times."""
from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml import native_room_night as night, native_room_plan as own
from tests.test_1642_room_night import ROOM_VALUES, Home, brussels  # noqa: F401
from tests.test_1912_room_plan import HOUSE, NS, T, rules_of

GATE = {**ROOM_VALUES, "only_above_turnover": True, "turnover_fallback": 6}
pytestmark = pytest.mark.usefixtures("brussels")


@pytest.fixture
def house(monkeypatch):
    home = Home(monkeypatch, GATE)

    def at(clock, outdoor, reading="off", day="2026-12-25"):
        home.outdoor, home.reading = outdoor, (reading,)
        return home.at(f"{day}T{clock}", monkeypatch)
    home.step = at
    return home


REAL = [("00:20", 6.4, "heat"), ("00:32", 5.4, "heat"), ("00:33", 5.6, "heat"), ("00:34", 6, "heat"), ("00:37", 6.3, "heat"),
        ("01:00", 6.9, "heat"), ("01:26", 7.2, "off"), ("02:10", 6.5, "off"), ("02:54", 5.2, "heat"), ("03:46", 6.2, "heat"),
        ("04:30", 5.5, "heat"), ("05:55", 4.5, "heat")]


def test_the_real_night_changes_once(house):
    assert house.step("00:00", 6.6) == "night"
    phases = [house.step(*row) for row in REAL]
    assert phases == ["night"] + ["cold"] * 11
    assert house.step("06:00", 4.4) == "day" and not house.state[night.COLD_KEY]
    assert house.step("23:00", 8) == "night"                     # the next night starts afresh


def test_one_wrong_value_does_not_cost_the_night(house):
    assert house.step("00:00", 8) == "night"
    assert house.step("01:00:00", -20) == "cold"
    assert house.step("01:00:30", 8) == "night"
    assert house.step("02:00", -20) == "cold" == house.step("02:05", None)      # no value is no proof
    assert house.step("02:06", 8) == "night"


def test_it_survives_a_restart_a_missing_sensor_and_a_function_that_is_off_for_a_moment(house):
    house.step("01:00", 5)
    house.step("01:03", 5)
    house.restart()
    assert house.step("01:10", None) == "cold" == house.step("01:20", 9)
    house.rows[night.ROOM]["effective"] = "off"
    assert house.step("01:30", 9) is None
    house.rows[night.ROOM]["effective"] = "act"
    assert house.step("01:40", 9) == "cold"
    saves = house.saves
    assert house.step("01:41", 5) == "cold" and house.saves == saves             # nothing is stored again and again


@pytest.mark.parametrize("change", [{"turnover_fallback": 3}, {"night_setpoint": 19}, {"only_above_turnover": False}])
def test_other_settings_are_judged_afresh(house, change):
    house.step("01:00", 5)
    assert house.step("01:03", 5) == "cold"
    house.rows[night.ROOM]["values"].update(change)
    assert house.step("01:10", 7) == "night"


def test_a_state_of_the_previous_version_is_judged_afresh(house):
    house.state[night.COLD_KEY] = '["2026-12-24", "22:00-06:00", 20.5, 6.0]'
    assert house.step("01:00", 7) == "night"


async def test_the_plan_keeps_the_day_target_after_the_first_cold_hour(monkeypatch):
    seen = {}

    def build(*, now, target_at, outdoor_at, **_kw):
        seen.update((k, target_at(now + k * 1800, outdoor_at(now + k * 1800, 0))) for k in range(48))

    async def run(fn):
        return fn()

    monkeypatch.setattr(own.room_plan, "build", build)
    rules = rules_of(**{key: GATE[key] for key in ("night_hours", "night_setpoint", "only_above_turnover", "turnover_fallback")}, setpoint=21.5)
    tonight = night._civil(rules, T) or night._civil(rules, T, adjacent="next")
    first = next(k for k in range(48) if tonight.start <= T + k * 1800)
    dip = first + 4

    async def plan(outdoor, state):
        c = NS(room_rules=rules, room_targets=None, detector=None, data=None, control=NS(state=state))
        await own.async_update(NS(async_add_executor_job=run), c, now=T, civil_end=T + 50400, house=HOUSE, prices=[(T - 60, 0.3)],
                               kind="fixed", listed=[], export_price=None, forecast=outdoor, spare={})
        return [seen[k] for k in range(first, first + 10)]

    assert await plan(lambda a, b: 9.0, {}) == [20.5] * 10
    assert await plan(lambda a, b: 4.0 if a == T + dip * 1800 else 9.0, {}) == [20.5] * 4 + [21.5] * 6
    assert await plan(lambda a, b: 9.0, {night.COLD_KEY: f"{night.cold_scope(rules, tonight.start)}|0"}) == [21.5] * 10
    rules["only_above_turnover"] = False
    assert await plan(lambda a, b: -4.0, {}) == [20.5] * 10                      # then the night target always counts
