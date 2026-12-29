"""Hot-water observations and planning use the same local calendar day."""
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest
from homeassistant.util import dt as dt_util

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.engine import dhw_tank as dt


@pytest.mark.parametrize(("month", "day", "day_hours"), [(12, 20, 24), (3, 29, 23), (10, 25, 25)])
async def test_dhw_today_and_tomorrow_follow_local_date(hass, monkeypatch, month, day, day_hours):
    zone = ZoneInfo("Europe/Brussels")
    with monkeypatch.context() as tz_patch:
        tz_patch.setattr(dt_util, "DEFAULT_TIME_ZONE", zone)
        now = datetime(2026, month, day, 0, 37, tzinfo=zone)
        prev = now - timedelta(days=1)
        c = SimpleNamespace(entry=MockConfigEntry(domain=du.DOMAIN), dhw_usage={}, options={"energy_tank": 230}, dhw_present=True,
                            db=SimpleNamespace(async_get_model_state=AsyncMock(return_value=None)))   # #1921: no log yet
        usage = du.DhwUsage(hass, c)
        usage.cache = [
            (prev.replace(hour=10).timestamp(), 50.0, dt.HEATING | dt.OBSERVED),
            # Exercise the civil-day boundary with an actual observed draw,
            # not held snapshots rejected by the modern onset provenance gate.
            (prev.replace(hour=11, minute=37).timestamp(), 50.0, dt.OBSERVED),
            (prev.replace(hour=11, minute=38).timestamp(), 46.0, dt.OBSERVED),
            (prev.replace(hour=11, minute=59).timestamp(), 46.0, dt.OBSERVED),
            (now.timestamp(), 46.0, 0),
        ]
        monkeypatch.setattr(usage, "_comfort", lambda *_: {})
        monkeypatch.setattr(usage.one_off, "public", lambda *_: {})
        usage.refresh(now.timestamp())
        assert c.dhw_usage["draws_week"] == 1
        assert c.dhw_usage["draws_today"] == c.dhw_usage["reheats_today"] == 0
        assert c.dhw_usage["observed_reheats"] == []
        # #1712: an earlier measured reheat is not activity today. The
        # retained, genuinely observed heating point survives local midnight.
        previous_ts = prev.replace(hour=10).timestamp()
        assert c.dhw_usage["last_observed_reheat"] == {
            "first_ts": previous_ts, "last_ts": previous_ts, "auxiliary": False,
        }
        # A Recorder hold is not a measured reheat and cannot replace it.
        usage.cache = [(previous_ts, 50.0, dt.HEATING), (now.timestamp(), 46.0, 0)]
        usage.refresh(now.timestamp())
        assert c.dhw_usage["last_observed_reheat"] is None

        monkeypatch.setattr(usage, "_read_onecta", AsyncMock(return_value={}))
        monkeypatch.setattr(usage, "_conn", lambda: None)
        monkeypatch.setattr(usage, "setpoint", lambda: (None, None))
        monkeypatch.setattr(du.ds, "dhw_cycles", AsyncMock(return_value=[]))
        monkeypatch.setattr(du.ds, "last_at_or_above", AsyncMock(return_value=None))
        monkeypatch.setattr(du.ds, "stats", AsyncMock(return_value={"first_ts": None}))
        items = [{"weekday": weekday, "time_s": i * 3600} for i, weekday in enumerate(du.dsch.WEEKDAYS)]
        monkeypatch.setattr(du.dsch, "reheats", lambda _: items)
        judge = Mock(return_value=[])
        monkeypatch.setattr(du.dsch, "judge", judge)
        boost = Mock(return_value={})
        monkeypatch.setattr(du.dboost, "plan", boost)
        await usage.async_judge_schedule(now.timestamp())
        today, tomorrow = boost.call_args.kwargs["days"]
        local_today = now.replace(hour=0, minute=0)
        local_tomorrow = local_today + timedelta(days=1)
        assert today == (local_today.timestamp(), du.dsch.WEEKDAYS[local_today.weekday()])
        assert tomorrow == (local_tomorrow.timestamp(), du.dsch.WEEKDAYS[local_tomorrow.weekday()])
        assert tomorrow[0] - today[0] == day_hours * 3600
        assert judge.call_args.args[0] == [items[local_tomorrow.weekday()]]


def test_last_observed_reheat_matches_bounded_forward_scan():
    """Earlier activity never extends over midnight or merges report gaps."""
    seen, blind = dt.HEATING | dt.OBSERVED, dt.HEATING
    flags = [0, seen, blind, seen, seen | dt.HEATER, blind, seen | dt.HEATER,
             0, *[blind] * 16, seen, *[blind] * 16, seen, seen]
    rows = [(float(i * 60), 40.0, flag) for i, flag in enumerate(flags)]
    # Add a two-minute-plus gap to cover interrupted reporting.
    rows[-1] = (rows[-2][0] + 240, 40.0, seen)
    for first in (0.0, 60.0, 360.0, 1800.0, 99999.0):
        for before in (0.0, 60.0, 300.0, 420.0, 2000.0, 99999.0):
            expected = dt.observed_reheats(rows, first, before - 1)
            assert dt.last_observed_reheat(rows, first, before) == (expected[-1] if expected else None)
    assert dt.last_observed_reheat([], 0, 500) is None
