"""Room temperature of rebuilt days from Home Assistant's long-term statistics.

Replay of a reported install: the runs of 2 - 18 November had no room
value (indoor_temp_avg 0.0, the room sensor was set later), so 17 rebuilt
days were left out as no_temperature although their heat was measured.
The recorder keeps the hourly mean of the room sensor for months: those
days get their room temperature from it.
"""
from __future__ import annotations

import datetime as dt
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.daikin_cycle_ml import coordinator as co
from custom_components.daikin_cycle_ml.const import BUILDING_ROOM_STATS_MARKER
from custom_components.daikin_cycle_ml.storage import building_history as bh
from custom_components.daikin_cycle_ml.storage import building_query as bq
from custom_components.daikin_cycle_ml.storage import reports as rs
from tests.test_508_period_reports_coordinator import _coord, _mk_db

# rebuilt days without a room value: day, t_out, heat_kwh, heat_sh_s, heating runtime_s, dhw runtime_s
NO_ROOM = [
    ("2026-11-04", 7.2, 81.778, 73578, 72352, 11069),
    ("2026-11-09", 4.9, 86.307, 83429, 82649, 3149),
    ("2026-11-12", 5.0, 84.509, 83002, 82286, 3269),
    ("2026-11-14", 2.9, 68.291, 74965, 73945, 9390),
]


def _hours(day: str, mean: float, n: int = 24, as_dt: bool = False) -> list[dict]:
    t0 = rs.day_start_ts(day)
    return [{"start": dt.datetime.fromtimestamp(t0 + h * 3600, dt.UTC) if as_dt else t0 + h * 3600, "mean": mean}
            for h in range(n)]


def test_room_from_statistics():
    rows = _hours("2026-11-04", 21.5) + _hours("2026-11-09", 21.0, as_dt=True)
    rows += _hours("2026-11-10", 21.0, n=12)                                   # half a day: out
    rows += [{"start": rs.day_start_ts("2026-11-04"), "mean": None},           # no mean
             {"start": rs.day_start_ts("2026-11-04"), "mean": True},
             {"start": rs.day_start_ts("2026-11-04"), "mean": 85.0},           # not a room
             {"start": "x", "mean": 20.0}]
    out = bh.room_from_statistics(rows)
    assert set(out) == {"2026-11-04", "2026-11-09"}
    assert out["2026-11-04"]["sum"] / out["2026-11-04"]["s"] == pytest.approx(21.5)
    assert bh.room_from_statistics(None) == {}


async def test_fill_room_and_the_fit_gets_the_days(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        conn = db._require()
        rows = []
        for day, o, kwh, s, run, dhw in NO_ROOM:
            rows.append((day, "all", {"outdoor_mean": o, "indoor_mean": None, "indoor_s": 0, "heat_sh_signed_kwh": kwh,
                                      "heat_sh_s": s, "building_reconstructed": True}, [], True))
            rows.append((day, "heating", {"runtime_s": run}, [], True))
            rows.append((day, "dhw", {"runtime_s": dhw}, [], True))
        rows.append(("2026-11-20", "all", {"indoor_s": 80000, "indoor_mean": 22.8, "indoor_source": "sensor"},
                     [], True))                                        # live: kept
        rows.append(("2026-11-21", "all", {"indoor_s": 30000, "indoor_mean": 23.9, "indoor_source": "cycles"},
                     [], True))                                        # from the runs: replaced
        await rs.upsert_days(conn, rows)
        before = await bq.heat_loss(conn, "2026-11-28")
        assert before["valid_days"] == 0 and before["rejected"] == {"no_temperature": 6}   # + 2 days without outdoor
        room = bh.room_from_statistics([r for d, *_ in NO_ROOM for r in _hours(d, 21.6)] + _hours("2026-11-20", 19.0)
                                       + _hours("2026-11-21", 22.4))
        assert await bh.fill_room(conn, room) == 5
        days = {r["day"]: r["data"] for r in await rs.fetch_days(conn, "2026-11-01", "2026-11-30", mode="all")}
        assert days["2026-11-04"]["indoor_mean"] == 21.6 and days["2026-11-04"]["indoor_source"] == "statistics"
        assert days["2026-11-20"]["indoor_mean"] == 22.8
        assert days["2026-11-21"]["indoor_mean"] == 22.4 and days["2026-11-21"]["indoor_source"] == "statistics"
        # a corrected room sensor replaces an earlier fill
        assert await bh.fill_room(conn, bh.room_from_statistics(_hours("2026-11-04", 20.9))) == 1
        day4 = (await rs.fetch_days(conn, "2026-11-04", "2026-11-04", mode="all"))[0]["data"]
        assert day4["indoor_mean"] == 20.9
        assert await bh.fill_room(conn, bh.room_from_statistics(_hours("2026-11-04", 21.6))) == 1
        after = await bq.heat_loss(conn, "2026-11-28")
        assert after["valid_days"] == 4 and after["rejected"] == {"no_temperature": 2}
    finally:
        await db.async_close()


async def test_statistics_from_the_recorder():
    assert await co._room_statistics(None, "sensor.room", 10) == []
    hass = MagicMock()
    hass.config.components = set()
    assert await co._room_statistics(hass, "sensor.room", 10) == []
    hass.config.components = {"recorder"}
    inst = MagicMock()
    inst.async_add_executor_job = AsyncMock(return_value={"sensor.room": [{"start": 1.0, "mean": 21.0}]})
    from unittest.mock import patch
    with patch("homeassistant.helpers.recorder.get_instance", return_value=inst):
        assert await co._room_statistics(hass, "sensor.room", 10) == [{"start": 1.0, "mean": 21.0}]
        args = inst.async_add_executor_job.call_args.args
        assert args[1] is hass and args[3] is None and args[4] == {"sensor.room"} and args[5] == "hour"
        assert args[7] == {"mean"}
        inst.async_add_executor_job.return_value = {}
        assert await co._room_statistics(hass, "sensor.other", 10) == []


async def test_coordinator_fills_once(tmp_path):
    from unittest.mock import patch
    db = await _mk_db(tmp_path)
    try:
        day, o, kwh, s, _run, _dhw = NO_ROOM[0]
        await rs.upsert_days(db._require(), [(day, "all", {"outdoor_mean": o, "indoor_s": 0, "heat_sh_signed_kwh": kwh,
                                                           "heat_sh_s": s}, [], True)])
        c = _coord(db)
        c.indoor_temp_entity = "sensor.room"
        stats = AsyncMock(return_value=_hours(day, 21.4))
        with patch.object(co, "_room_statistics", stats):
            assert await c._maybe_fill_room_statistics() is True
            assert (await db.async_get_model_state(BUILDING_ROOM_STATS_MARKER)) == {
                "completed": True, "days": 1, "entity": "sensor.room"}
            assert await c._maybe_fill_room_statistics() is False          # same sensor: once
            # another room sensor (options change -> reload): its statistics replace the fill
            c.indoor_temp_entity = "sensor.living"
            stats.return_value = _hours(day, 20.7)
            assert await c._maybe_fill_room_statistics() is True
            assert stats.call_args.args[1] == "sensor.living"
            row = (await rs.fetch_days(db._require(), day, day, mode="all"))[0]["data"]
            assert row["indoor_mean"] == 20.7
            assert (await db.async_get_model_state(BUILDING_ROOM_STATS_MARKER))["entity"] == "sensor.living"
            # nothing filled: no refresh needed, still marked
            stats.return_value = []
            c.indoor_temp_entity = "sensor.other"
            assert await c._maybe_fill_room_statistics() is True
            # the service fills too
            c.indoor_temp_entity = "sensor.living"
            stats.return_value = _hours(day, 20.7)
            out = await c.async_recompute_building()
            assert out["room_days"] == 1
        c.indoor_temp_entity = None
        assert await c._fill_room_statistics() == 0
    finally:
        await db.async_close()


async def test_coordinator_no_db_mock_and_failure(tmp_path):
    assert await _coord(None)._maybe_fill_room_statistics() is False
    assert await _coord(None)._fill_room_statistics() == 0
    c = _coord(AsyncMock())
    c.db.async_get_model_state.return_value = None
    assert await c._maybe_fill_room_statistics() is False
    db = await _mk_db(tmp_path)
    await db.async_close()                      # closed: the fill fails, never raises
    assert await _coord(db)._maybe_fill_room_statistics() is False



@pytest.fixture
def mock_recorder_before_hass(request):
    # The repository's autouse options fixture initializes HA before explicit
    # test dependencies; Recorder needs its DB fixture first.
    if "recorder_mock" in request.fixturenames:
        request.getfixturevalue("recorder_db_url")


@pytest.mark.expected_lingering_timers(True)
@pytest.mark.expected_lingering_tasks(True)
async def test_recorder_temperature_history_is_celsius_but_soc_stays_percent(recorder_mock, hass):
    from homeassistant.components.recorder.statistics import StatisticMeanType, async_import_statistics

    start = dt.datetime.now(dt.UTC).replace(minute=0, second=0, microsecond=0) - dt.timedelta(hours=3)
    for entity, unit_class, unit, value in (
        ("sensor.room_f", "temperature", "°F", 68.0),
        ("sensor.battery_soc", None, "%", 60.0),
    ):
        hass.states.async_set(entity, str(value), {"unit_of_measurement": unit})
        async_import_statistics(hass, {
            "source": "recorder", "statistic_id": entity, "name": entity,
            "has_sum": False, "mean_type": StatisticMeanType.ARITHMETIC,
            "unit_class": unit_class, "unit_of_measurement": unit,
        }, [{"start": start, "mean": value}])
    await recorder_mock.async_block_till_done()
    room = await co._room_statistics(hass, "sensor.room_f", 1)
    soc = await co._room_statistics(hass, "sensor.battery_soc", 1)
    assert room[0]["mean"] == pytest.approx(20.0)
    assert soc[0]["mean"] == pytest.approx(60.0)


def test_fractional_local_midnight_only_keeps_full_hour_buckets():
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("Asia/Kolkata")
    start = dt.datetime(2026, 11, 4, tzinfo=tz).timestamp()
    rows = [{"start": start - 1800 + h * 3600, "mean": 21.0} for h in range(25)]
    result = bh.room_from_statistics(rows, tz)
    assert result == {"2026-11-04": {"sum": 21.0 * 23 * 3600, "s": 23 * 3600}}
