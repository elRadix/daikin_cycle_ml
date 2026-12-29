"""One-off recovery must keep an unrestored day and its original tank."""
# ruff: noqa: F811 -- imported pytest fixtures are injected by name

from __future__ import annotations

import copy
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import dhw_once as do
from custom_components.daikin_cycle_ml import dhw_week as dw
from tests.test_1619_week_set import TANK, _done, onecta  # noqa: F401
from tests.test_1903_extra_run import unit  # noqa: F401


@pytest.mark.parametrize("restriction", ["settable", "isReadOnly", "missing_day"])
async def test_recovery_needs_a_restored_day(
    unit: Any, restriction: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = unit
    notes: list[str] = []
    monkeypatch.setattr(
        do.persistent_notification,
        "async_create",
        lambda *a, **k: notes.append(k["notification_id"]),
    )
    await s.judge()
    assert "at" in await s.press() and await _done(s) == "done"
    changed = copy.deepcopy(s.tuesday())
    program = s.daikin["heating"][s.program]
    if restriction == "settable":
        program["settable"] = False
    elif restriction == "isReadOnly":
        program.setdefault("meta", {})["isReadOnly"] = True
    else:
        del program["actions"]["tuesday"]
    s.now = s.once.row["end_ts"] + do.LATE_S + 1
    await s.once.async_tick(s.now)
    assert s.once.row and s.kept and len(s.sent) == 1 and len(notes) == 1
    if restriction == "settable":
        program["settable"] = True
    elif restriction == "isReadOnly":
        program["meta"]["isReadOnly"] = False
    else:
        program["actions"]["tuesday"] = changed
    s.now += do.RETRY_S + 1
    await s.once.async_tick(s.now)
    assert s.once.row and len(s.sent) == 2 and s.tuesday() == s.day
    s.now += do.RETRY_S + 1
    await s.once.async_tick(s.now)
    assert s.once.row == {}


@pytest.mark.parametrize("scope", ["tank", "smart"])
async def test_recovery_rechecks_ownership_after_fetch(
    unit: Any, scope: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = unit
    await s.judge()
    await s.press()
    assert await _done(s) == "done"
    old_check = s.week.check

    async def check() -> bool:
        result = await old_check()
        if scope == "tank":
            s.tank = "water_heater.other"
            await s.judge()
        else:
            s.hass.data[do.cloud_schedule.KEY][TANK].held = True
        return result

    monkeypatch.setattr(s.week, "check", check)
    s.now = s.once.row["end_ts"] + do.AFTER_S + 1
    await s.once.async_tick(s.now)
    assert s.once.row and len(s.sent) == 1


async def test_read_only_already_restored_is_confirmation(unit: Any) -> None:
    s = unit
    await s.judge()
    await s.press()
    assert await _done(s) == "done"
    program = s.daikin["heating"][s.program]
    program["actions"]["tuesday"] = copy.deepcopy(s.day)
    program["settable"] = False
    s.now = s.once.row["end_ts"] + do.AFTER_S + 1
    await s.once.async_tick(s.now)
    assert s.once.row == {} and len(s.sent) == 1


@pytest.mark.parametrize("scope", ["tank", "schedule", "smart"])
async def test_start_rechecks_scope_after_durable_save(
    unit: Any, scope: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = unit
    await s.judge()
    old_save = s.once._save

    async def save(row: dict[str, Any]) -> None:
        await old_save(row)
        if not row:
            return
        if scope == "tank":
            s.tank = "water_heater.other"
            await s.judge()
        elif scope == "schedule":
            s.program = "scheduleHeatingMode2"
            await s.judge()
        else:
            s.hass.data[do.cloud_schedule.KEY][TANK].held = True

    monkeypatch.setattr(s.once, "_save", save)
    assert await s.press() in ("changed", "smart")
    assert s.once.row == {} and s.sent == []


async def test_freshness_rechecks_smart_claim_after_fetch(
    onecta: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = onecta
    await s.judge()
    old_check = s.week.check

    async def check() -> bool:
        result = await old_check()
        cloud = s.hass.data[do.cloud_schedule.KEY][TANK]
        cloud.claimed, cloud.wanted = dw.time.time(), True
        return result

    monkeypatch.setattr(s.week, "check", check)
    assert await s.ask() == "smart" and s.sent == []


@pytest.mark.parametrize(
    ("when", "zone_name", "start_hour", "start_minute"),
    [
        ((2026, 3, 29, 1, 24), "Europe/Brussels", 1, 40),
        ((2026, 12, 29, 1, 24), "Asia/Kathmandu", 1, 40),
        ((2026, 10, 4, 1, 24), "Australia/Lord_Howe", 1, 40),
        ((2026, 10, 25, 1, 24), "Europe/Brussels", 1, 40),
    ],
)
async def test_one_off_uses_real_civil_schedule_end(
    unit: Any, when: tuple[int, ...], zone_name: str, start_hour: int, start_minute: int
) -> None:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from custom_components.daikin_cycle_ml.engine.dhw_schedule import time_s

    s = unit
    zone = ZoneInfo(zone_name)
    await s.hass.config.async_set_time_zone(zone_name)
    s.now = datetime(*when, tzinfo=zone).timestamp()
    await s.judge()
    assert "at" in await s.press()
    row = s.once.row
    start, end = [datetime.fromtimestamp(row[key], zone) for key in ("start_ts", "end_ts")]
    assert (start.hour, start.minute) == (start_hour, start_minute)
    expected_end = min(
        t
        for key in row["after"]
        if (t := time_s(key)) is not None and t > start_hour * 3600 + start_minute * 60
    )
    assert end.hour * 3600 + end.minute * 60 == expected_end
    assert start.date() == end.date() and await _done(s) == "done"


async def test_one_off_does_not_guess_at_repeated_local_hour(unit: Any) -> None:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    s = unit
    zone = ZoneInfo("Europe/Brussels")
    await s.hass.config.async_set_time_zone(zone.key)
    s.now = datetime(2026, 10, 25, 1, 44, tzinfo=zone).timestamp()
    await s.judge()
    assert await s.press() == "overlap"
    assert s.once.row == {} and s.sent == []


@pytest.mark.parametrize(
    "change", ["late_save", "read_only_meta", "read_only_settable", "permission_revoked"]
)
async def test_start_rechecks_authorization_after_slow_storage(
    unit: Any, change: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = unit
    await s.judge()
    old_save = s.once._save

    async def save(row: dict[str, Any]) -> None:
        await old_save(row)
        if not row:
            return
        if change == "late_save":
            s.now = row["start_ts"] + 1
        elif change == "permission_revoked":
            s.connection.user.permissions.check_entity.return_value = False
        else:
            program = s.daikin["heating"][s.program]
            if change == "read_only_meta":
                program.setdefault("meta", {})["isReadOnly"] = True
            else:
                program["settable"] = False
            s.local = copy.deepcopy(s.daikin)
            await s.judge()

    monkeypatch.setattr(s.once, "_save", save)
    assert await s.press() in ("changed", "read_only", "unauthorized")
    assert s.once.row == {} and s.sent == []


@pytest.mark.parametrize("when", ["before_fetch", "after_fetch"])
async def test_restore_does_not_override_a_new_smart_claim(
    unit: Any, when: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = unit
    await s.judge()
    await s.press()
    assert await _done(s) == "done"
    cloud = s.hass.data[do.cloud_schedule.KEY][TANK]
    if when == "before_fetch":
        cloud.wanted, cloud.claimed = True, dw.time.time()
    else:
        old_check = s.week.check

        async def check() -> bool:
            result = await old_check()
            cloud.wanted, cloud.claimed = True, dw.time.time()
            return result

        monkeypatch.setattr(s.week, "check", check)
    s.now = s.once.row["end_ts"] + do.AFTER_S + 1
    await s.once.async_tick(s.now)
    assert s.once.row and len(s.sent) == 1


@pytest.mark.parametrize("when", ["before_fetch", "after_fetch"])
async def test_recovery_withdrawn_schedule_source(
    unit: Any, when: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = unit
    await s.judge()
    await s.press()
    assert await _done(s) == "done"
    if when == "before_fetch":
        s.coordinator.dhw_schedule = None
    else:
        old_check = s.week.check

        async def check() -> bool:
            result = await old_check()
            s.coordinator.dhw_schedule = None
            return result

        monkeypatch.setattr(s.week, "check", check)
    s.now = s.once.row["end_ts"] + do.AFTER_S + 1
    await s.once.async_tick(s.now)
    assert s.once.row and len(s.sent) == 1


async def test_nonexistent_stop_and_short_elapsed_run_are_not_scheduled(unit: Any) -> None:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    s = unit
    zone = ZoneInfo("Europe/Brussels")
    await s.hass.config.async_set_time_zone(zone.key)
    s.now = datetime(2026, 3, 29, 1, 4, tzinfo=zone).timestamp()
    # The ordinary run lasts one hour. All civil 01:xx starts either end in a missing hour
    # or are too brief in real time. Start only once the clock moves to 03:00.
    actions = s.daikin["heating"][s.program]["actions"]
    for day in actions:
        actions[day] = {
            "00:00:00": {"domesticHotWaterTemperature": "turn_off"},
            "12:00:00": {"domesticHotWaterTemperature": "comfort"},
            "13:00:00": {"domesticHotWaterTemperature": "turn_off"},
        }
    s.local = copy.deepcopy(s.daikin)
    await s.judge()
    assert "at" in await s.press()
    start = datetime.fromtimestamp(s.once.row["start_ts"], zone)
    assert (start.hour, start.minute) == (3, 0)
    assert s.once.row["end_ts"] - s.once.row["start_ts"] >= 3600
    assert await _done(s) == "done"
