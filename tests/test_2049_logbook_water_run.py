"""#2049: the Logbook says what became of a planned hot-water run, from what the heat pump reports."""
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.native_notification_center import NotificationCenter
from tests.test_1725_notification_policy import NOW, _center

WATER = "smart_hot_water"
START = NOW + 600
END = START + 3600
STATUS = {"requested_modes": {WATER: "off"}}


def _day(now, *runs):
    return {"ts": now, "price_kind": "dynamic", "actions": [
        {"kind": "dhw_reheat", "start": at, "end": at + 3600, "moved": moved} for at, moved in runs]}


@pytest.fixture
def house(hass, monkeypatch):
    center, _ = _center(hass, monkeypatch)
    coordinator = center.runtime.tracker.coordinator

    def tick(now, *runs, heating=False, live=True):
        coordinator.data = SimpleNamespace(last_success_ts=now if live else NOW, mode="dhw" if heating else "heating", state="running")
        center.observe(STATUS, _day(now, *runs), now)
        return [row["status"] for row in reversed(center.view())]
    yield center, tick
    center.close()


async def test_a_run_that_started_is_never_cancelled(house):
    center, tick = house
    tick(NOW, (START, False))
    assert tick(START + 60) == ["proposed"]
    assert tick(START + 120, heating=True) == ["proposed", "started"]
    for minute in range(3, 90):
        rows = tick(START + 60 * minute, heating=True)
    assert rows == ["proposed", "started"]
    assert center.view()[0]["start"] == START


@pytest.mark.parametrize("off", [True, False])
async def test_a_run_that_did_not_start_says_so(house, off):
    center, tick = house
    center.runtime.tracker.coordinator.dhw_usage = {"water_off": off}
    tick(NOW, (START, False))
    for minute in range(61):
        rows = tick(START + 60 * minute)
    assert rows == ["proposed", "not_started"]
    assert center.view()[0].get("reason") == ("dhw_off" if off else None)


async def test_without_readings_nobody_knows(house):
    _, tick = house
    tick(NOW, (START, False))
    for minute in range(61):
        rows = tick(START + 60 * minute, live=False)
    assert rows == ["proposed", "unknown"]


async def test_the_next_run_and_an_extra_run_are_their_own_lines(house):
    """1 January: an extra run at 01:00 before the usual one at 12:00 was told as two moves."""
    _, tick = house
    later = START + 11 * 3600
    tick(NOW, (later, False))
    assert tick(NOW + 60, (START, False), (later, False)) == ["proposed", "proposed"]
    assert tick(START + 60, (later, False), heating=True) == ["proposed", "proposed", "started", "proposed"]
    assert tick(START + 120, (later - 3600, True), heating=True)[-1] == "rescheduled"


async def test_an_hour_that_was_only_proposed_is_not_a_run_that_failed(house):
    _, tick = house
    usual = START + 1800
    tick(NOW, (START, True))
    for minute in range(1, 120):
        rows = tick(START + 60 * minute, *([(usual, False)] if START + 60 * minute < usual else []), heating=minute > 31)
    assert rows == ["proposed", "rescheduled", "started"]


async def test_a_restart_during_the_run_keeps_following_it(house, hass):
    center, tick = house
    tick(NOW, (START, False))
    tick(START + 60)
    again = NotificationCenter(center.runtime)
    await again.store.async_save({"history": center.log, "seen": center._seen()})
    await again.load()
    assert again.water == (START, END)
    again.runtime.tracker.coordinator.data = SimpleNamespace(last_success_ts=START + 300, mode="dhw", state="running")
    again.observe(STATUS, _day(START + 300), START + 300)
    assert again.view()[0]["status"] == "started"
    again.close()


async def test_a_finished_solar_boost_is_not_cancelled_and_the_next_one_is_new(house):
    center, _ = house

    def boosts(now, *starts):
        center.observe(STATUS, {"ts": now, "price_kind": "dynamic", "actions": [
            {"kind": "solar_boost", "start": at, "end": at + 3600} for at in starts]}, now)
        return [row["status"] for row in reversed(center.view())]
    assert boosts(NOW, START, END + 600) == ["proposed"]
    assert boosts(END + 60, END + 600) == ["proposed", "proposed"]
    assert boosts(END + 600 + 3660) == ["proposed", "proposed"]
