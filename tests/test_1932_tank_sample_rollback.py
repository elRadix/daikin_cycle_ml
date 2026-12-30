"""Observe tank data across a real HA clock correction and reload."""

import json
import random
from datetime import UTC, datetime, timedelta

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP, DOMAIN
from custom_components.daikin_cycle_ml.engine import dhw_tank as dtank
from custom_components.daikin_cycle_ml.engine.notification_engine import BINARY_ALERT_MAP
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from tests import test_574_blueprints as blueprint
from tests.test_574_blueprint_support import FIX
from tests.test_588_card_setup import real_reload  # noqa:F401

T0 = datetime(2026, 12, 29, 23, 10, tzinfo=UTC)


def _attrs(temp):
    attrs = json.loads(FIX.read_text())["source"]["attributes"]
    attrs[ATTR_DHW_TANK_TEMP] = float(temp)
    return attrs


async def _install(hass, tag, temp, *, muted=False):
    source = f"sensor.night_unit_{tag}"
    hass.states.async_set(source, "Online", _attrs(temp))
    opts = {
        "compressor_rps_threshold": 3,
        "energy_tank": 230 if tag == "a" else 300,
        "persistent_enabled": False,
        "notify_service": f"notify.night_fixture_{tag}",
        "quiet_hours_enabled": True,
        "quiet_hours_start": "22:00",
        "quiet_hours_end": "07:00",
        **{f"alert_enabled_{kind}": False for kind in BINARY_ALERT_MAP},
    }
    opts["alert_enabled_source_stale"] = not muted
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=f"fixture {tag}",
        data={"source_sensor": source, "model": "erga08evh7"},
        options=opts,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry, source


async def _row(c, stamp):
    rows = await ds.fetch(c.db._require(), stamp, until=stamp)
    assert len(rows) == 1
    return rows[0]


async def _observe_sample(hass, c, source, temp, stamp):
    hass.states.async_set(source, "Online", _attrs(temp))
    await c.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not c.data.hydraulics_source_unavailable
    await c.dhw_tank.async_sample(stamp)
    row = await _row(c, stamp)
    assert row[1] == temp and dtank.observed(row[2]), row
    return row


async def _integrity(c):
    async with c.db._require().execute("PRAGMA quick_check") as cur:
        assert [tuple(x) for x in await cur.fetchall()] == [("ok",)]
    async with c.db._require().execute("PRAGMA foreign_key_check") as cur:
        assert not await cur.fetchall()


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("seed", [31231])
async def test_rollback_cannot_replace_observed_tank_row_with_future_held_value(
    hass, freezer, tmp_path, seed
):
    """Real live sample and duplicate minute, future report, clock rollback, DB and reload."""
    hass.config.config_dir = str(tmp_path)
    freezer.move_to(T0)
    rng = random.Random(seed)
    stamp = T0.timestamp()
    entry, source = await _install(hass, "a", 45, muted=True)
    c = entry.runtime_data
    try:
        first = await _observe_sample(hass, c, source, 45, stamp)
        freezer.tick(15)
        hass.states.async_set(source, "Online", _attrs(46))
        await c.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        await c.dhw_tank.async_sample(stamp + 15)
        first = await _row(c, stamp)
        assert first[1] == 46 and dtank.observed(first[2])
        freezer.tick(165)
        second = await _observe_sample(hass, c, source, float(rng.randint(53, 58)), stamp + 180)
        assert second[1] > first[1]
        # Clock corrected backward; HA still exposes the newer report. The
        # snapshot is held/future, not another observation for the old minute.
        freezer.move_to(T0)
        temp, latest, _ = c.dhw_tank._tank_observation()
        assert temp == second[1] and latest > stamp
        try:
            await c.dhw_tank.async_sample(stamp)
        except ds.SampleBusy:
            pass  # fail-closed binding is equally acceptable
        assert await _row(c, stamp) == first, (
            "unobserved future-held row replaced a real observed measurement"
        )
        assert await _row(c, stamp + 180) == second
        assert first in c.dhw_tank.cache and second in c.dhw_tank.cache
        assert c.dhw_tank.cache == sorted(c.dhw_tank.cache)
        freezer.move_to(T0 + timedelta(minutes=4))
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        recovered = entry.runtime_data
        assert recovered is not c and await _row(recovered, stamp) == first
        await _integrity(recovered)
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize(
    ("prior_flags", "new_flags", "expected"),
    [
        (dtank.OBSERVED, 0, (46.0, dtank.OBSERVED)),
        (dtank.OBSERVED, dtank.OBSERVED | dtank.HOURLY, (46.0, dtank.OBSERVED)),
        (dtank.OBSERVED, dtank.OBSERVED, (57.0, dtank.OBSERVED)),
        (0, 0, (57.0, 0)),
        (dtank.HOURLY, dtank.OBSERVED, (57.0, dtank.OBSERVED)),
    ],
)
async def test_storage_observation_precedence(tmp_path, prior_flags, new_flags, expected):
    import aiosqlite

    path = str(tmp_path / "precedence.db")
    async with aiosqlite.connect(path) as conn:
        await ds.migrate_v36(conn)
        await ds.insert(conn, [(60.0, 46.0, prior_flags), (120.0, 60.0, dtank.OBSERVED)])
        committed = []
        await ds.insert_live(path, (60.0, 57.0, new_flags), committed.append, [])
        persisted = await ds.fetch(conn, 0)
        assert persisted == [(60.0, *expected), (120.0, 60.0, dtank.OBSERVED)]
        if prior_flags == dtank.OBSERVED and not dtank.observed(new_flags):
            assert committed == [persisted]  # actual restored cache suffix
        else:
            assert committed == [[]]


@pytest.mark.parametrize(
    ("new_flags", "expected"),
    [
        (0, (46.0, dtank.OBSERVED)),
        (dtank.OBSERVED, (57.0, dtank.OBSERVED)),
    ],
)
async def test_pending_observation_beats_held_not_newer_observed(tmp_path, new_flags, expected):
    import aiosqlite

    path = str(tmp_path / "pending.db")
    async with aiosqlite.connect(path) as conn:
        await ds.migrate_v36(conn)
        await ds.insert(conn, [(120.0, 60.0, dtank.OBSERVED)])
        committed = []
        # The frozen older pending value and current write have the same
        # minute; only a genuinely observed newer sample supersedes it.
        await ds.insert_live(
            path, (60.0, 57.0, new_flags), committed.append, [(60.0, 46.0, dtank.OBSERVED)]
        )
        assert await ds.fetch(conn, 0) == [(60.0, *expected), (120.0, 60.0, dtank.OBSERVED)]
        assert committed == [[(60.0, *expected), (120.0, 60.0, dtank.OBSERVED)]]


async def test_pending_queue_keeps_observed_during_repeated_refusal(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    import aiosqlite

    from tests.test_1457_dhw_sample_contention import EXPECTED, NOW, _sampler

    path = tmp_path / "queue.db"
    async with aiosqlite.connect(path) as conn:
        await ds.migrate_v36(conn)
        usage = _sampler(conn, monkeypatch, path)
        with monkeypatch.context() as m:
            m.setattr(ds, "insert_live", AsyncMock(side_effect=ds.SampleBusy("busy")))
            with pytest.raises(ds.SampleBusy):
                await usage.async_sample(NOW)
            usage.coordinator.data.attrs[ATTR_DHW_TANK_TEMP] = 57.0
            m.setattr(usage, "_tank_observation", lambda: (57.0, NOW + 180, "sensor.tank"))
            with pytest.raises(ds.SampleBusy):
                await usage.async_sample(NOW)
        assert list(usage._pending_samples.values()) == [EXPECTED]
        monkeypatch.setattr(usage, "_tank_observation", lambda: (57.0, NOW + 180, "sensor.tank"))
        assert await usage.async_sample(NOW)
        assert await ds.fetch(conn, 0) == usage.cache == [EXPECTED]
        assert not usage._pending_samples


async def test_new_out_of_order_minute_keeps_cache_chronological(tmp_path, monkeypatch):
    import aiosqlite

    from tests.test_1457_dhw_sample_contention import EXPECTED, NOW, _sampler

    path = tmp_path / "out-of-order.db"
    async with aiosqlite.connect(path) as conn:
        await ds.migrate_v36(conn)
        usage = _sampler(conn, monkeypatch, path)
        assert await usage.async_sample(NOW + 60)
        assert await usage.async_sample(NOW)
        assert usage.cache == await ds.fetch(conn, 0)
        assert [row[0] for row in usage.cache] == [EXPECTED[0], EXPECTED[0] + 60]
