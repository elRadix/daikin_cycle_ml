"""Quiet hours share the turnover guard's exclusive selector, never a second writer."""
from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from homeassistant.util import dt as dt_util

from custom_components.daikin_cycle_ml.native_actions import plan
from custom_components.daikin_cycle_ml.native_profiles import MILD, Source, present
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_quiet import hours, inside, quiet_hold, quiet_start
from tests.test_1086_fleet import make
from tests.test_1086_profiles import decide, native


def test_local_minutes(monkeypatch):
    zone = ZoneInfo("Europe/Brussels")
    monkeypatch.setattr(dt_util, "as_local", lambda utc: utc.astimezone(zone))
    assert hours("22:30-06:00") == (1350, 360)
    for invalid in ("22:30-22:30", "24:00-03:00", "12:60-00:00", True, ""):
        with pytest.raises(Blocked, match="invalid_preferences"):
            native(MILD, quiet_hours=invalid)
    for fold in (0, 1):
        instant = datetime(2026, 10, 25, 2, 15, tzinfo=zone, fold=fold)
        assert inside((1350, 360), instant.timestamp())
    assert not inside((1350, 360), datetime(2026, 3, 29, 6, tzinfo=zone).timestamp())
    assert inside((1350, 360), datetime(2026, 3, 28, 22, 30, tzinfo=zone).timestamp())
    row = present({MILD: Source("one", "sensor.cycle", "scope", None)}, {"revision": 0, "profiles": {}})[0]
    assert row["profiles"][MILD]["values"]["quiet_hours"] == "off"


async def test_quiet_selector_and_return(hass, tmp_path, monkeypatch):
    zone = ZoneInfo("Europe/Brussels")
    monkeypatch.setattr(dt_util, "as_local", lambda utc: utc.astimezone(zone))
    now = datetime(2026, 3, 29, 1, 45, tzinfo=zone).timestamp()
    site = await make(hass, tmp_path, MILD)
    item = native(MILD, quiet_hours="22:00-06:00", target_temp=20)
    prefs = dict(item.inputs)
    frame = replace(site.live.conditions.frame, observed=now, elapsed_minutes=90)
    conditions = replace(site.live.conditions, frame=frame)
    assert quiet_start(prefs, frame, now)
    assert not quiet_start(dict(prefs, quiet_hours="22:00-03:15"), frame, now)
    assert not quiet_start(prefs, replace(frame, room_c=20), now)
    assert not quiet_hold(prefs, frame, now + 5 * 3600)
    assert decide(item, frame=frame, now=now)["decisions"][MILD] == "quiet_window"
    assert plan(item, conditions, now)[0].after == "Always on"
    assert not plan(item, replace(conditions, frame=replace(frame, defrost=True)), now)
    assert not plan(item, replace(conditions, readings=("Always on",)), now)
    from custom_components.daikin_cycle_ml.native_fleet import State, execute
    from unittest.mock import AsyncMock
    from dataclasses import asdict

    change = plan(item, conditions, now)[0]
    held = replace(conditions, readings=(change.after,))
    state = State("site", phase="standalone", changes=[asdict(change)], count=1, held_since=now)
    live = replace(site.live, conditions=held, legacy="standalone")
    port = AsyncMock()
    assert await execute(live, item, state, port, now, AsyncMock()) == "holding"
    cold = replace(held, frame=replace(frame, room_c=19))
    assert await execute(replace(live, conditions=cold), item, state, port, now, AsyncMock()) == "returning"
    port.send.assert_awaited_once_with(*change.service(True))
