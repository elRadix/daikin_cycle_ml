"""Backend calendar regressions on a UTC host with a Brussels HA clock."""
import time
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import curve_advice
from custom_components.daikin_cycle_ml.storage.db import CycleDB

BRUSSELS = ZoneInfo("Europe/Brussels")


@pytest.mark.parametrize("now", [
    datetime(2026, 12, 19, 23, 30, tzinfo=UTC),
    datetime(2026, 3, 29, 22, 30, tzinfo=UTC),
])
async def test_two_point_curve_reads_latest_home_assistant_date(hass, monkeypatch, now):
    monkeypatch.setattr(hass.config, "time_zone", "Europe/Brussels")
    monkeypatch.setattr(curve_advice, "time", SimpleNamespace(
        strftime=time.strftime, localtime=time.gmtime,
    ))
    read = AsyncMock(return_value=[])
    db = SimpleNamespace(_require=lambda: None, async_get_model_state=AsyncMock(return_value=None))
    coord = SimpleNamespace(db=db)
    monkeypatch.setattr(curve_advice.rp, "fetch_days", read)
    monkeypatch.setattr(curve_advice, "async_evidence", AsyncMock(return_value={"tracking": {"gap_k": None}}))
    monkeypatch.setattr(curve_advice, "async_notify_change", AsyncMock(return_value=False))
    await curve_advice.async_refresh(hass, coord, now.timestamp())
    local_today = now.astimezone(BRUSSELS).date()
    read.assert_awaited_once_with(
        None, (local_today - timedelta(days=curve_advice.DAYS)).isoformat(), local_today.isoformat(),
    )


@pytest.mark.parametrize(("start", "touches", "existing"), [
    # Dec 20 in HA, Dec 19 on the host. A day without retained COP cannot be invented.
    (datetime(2026, 12, 19, 23, 5, tzinfo=UTC), {"2026-12-20"}, None),
    # Ends exactly at local midnight before the spring DST transition.
    (datetime(2026, 3, 28, 22, 40, tzinfo=UTC), {"2026-03-28"}, None),
    # The lost cycle crosses local midnight on the short DST day.
    (datetime(2026, 3, 29, 21, 50, tzinfo=UTC), {"2026-03-29", "2026-03-30"}, None),
    (datetime(2026, 12, 19, 23, 5, tzinfo=UTC), {"2026-12-20"}, "incomplete"),
    (datetime(2026, 12, 19, 23, 5, tzinfo=UTC), {"2026-12-20"}, "differing_mode"),
    (datetime(2026, 12, 19, 23, 5, tzinfo=UTC), set(), "finalized"),
])
async def test_first_v32_reconstruction_only_rebuilds_touched_local_dates(tmp_path, monkeypatch, start, touches, existing):
    # Freeze the legacy host timezone logic as UTC without changing process globals.
    from custom_components.daikin_cycle_ml.storage import db as db_mod

    class UtcHostDate(date):
        @classmethod
        def fromtimestamp(cls, timestamp):
            return datetime.fromtimestamp(timestamp, UTC).date()

    monkeypatch.setattr(db_mod, "_dt", SimpleNamespace(
        date=UtcHostDate, timedelta=timedelta, tzinfo=type(BRUSSELS),
    ))
    db = CycleDB(tmp_path / "v32-calendar.db", report_tz=BRUSSELS)
    await db.async_open()
    try:
        await db.async_initialize()
        await db.async_ensure_cop_samples_table()
        await db.async_create_cop_hourly_v14()
        ts = start.timestamp()
        for st, en in ((ts - 1800, ts - 1500), (ts + 1200, ts + 1500)):
            await db.async_insert_cycle({
                "start_ts": st, "end_ts": en, "duration_s": int(en - st),
                "mode": "heating", "quality_score": 90, "is_transient": 0,
            })
        conn = db._require()
        for offset in (0, 300, 600, 900):
            await conn.execute(
                "INSERT INTO cop_samples (ts, cop, mode, source, is_transition_artifact) "
                "VALUES (?, 4, 'heating', 'interval', 0)", (ts + offset,),
            )
        historical = (99, 50000) if existing == "incomplete" else (1, 200)
        if existing == "finalized":
            await db.async_set_model_state("retention.finalized_day.2026-12-20", {"finalized": True})
        elif existing:
            # Even a new heating run with greater totals cannot replace a DHW summary.
            await conn.execute(
                "INSERT INTO daily_summary (day, mode, cycles, total_duration_s, updated_ts) "
                "VALUES ('2026-12-20', 'dhw', ?, ?, 0)", historical,
            )
        await conn.commit()
        got = await db.async_migrate_to_v32()
        assert got["runs_rebuilt"] == 1
        assert got["days_rerolled"] == (0 if existing else len(touches))
        async with conn.execute("SELECT day, cycles, total_duration_s FROM daily_summary") as cur:
            rows = {r[0]: tuple(r[1:]) for r in await cur.fetchall()}
        assert set(rows) == touches
        if existing and existing != "finalized":
            assert rows["2026-12-20"] == historical
        assert await db.async_migrate_to_v32() == {"skipped": 1}
    finally:
        await db.async_close()
