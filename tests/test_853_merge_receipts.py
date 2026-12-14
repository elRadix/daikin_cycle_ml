"""Forward-merge replay receipts and retention protection use real SQLite."""

import pytest
from freezegun import freeze_time

from tests.test_443_ml_v2_wiring import _rec
from tests.test_443_ml_v2_wiring import db as db

START = 1767952800.0


@pytest.mark.parametrize("bridge", [False, True])
async def test_absorbed_start_dedup_survives_reopen(db, bridge):
    first = _rec(START, cop_sample_count=4)
    keeper, _ = await db.async_insert_cycle_with_learning(first, {"first": True})
    second = _rec(first["end_ts"] + 30, cop_sample_count=4)
    if bridge:
        transient = _rec(second["start_ts"], is_transient=True, duration_s=40,
                         end_ts=second["start_ts"] + 40, mode="heating", cop_sample_count=4)
        assert await db.async_insert_cycle(transient)
        second = _rec(transient["end_ts"] + 30, cop_sample_count=4)
    _, absorbed = await db.async_insert_cycle_with_learning(second, {"absorbed": True})
    assert absorbed == (2 if bridge else 1)
    await db.async_close()
    await db.async_open()
    assert await db.async_cycle_learning_absorbed(second["start_ts"])
    assert await db.async_insert_cycle_with_learning(second, {"absorbed": True}) == (None, 0)
    if bridge:
        assert await db.async_cycle_learning_absorbed(transient["start_ts"])
        assert await db.async_insert_cycle(transient) is None
    assert (await db.async_pending_cycle_learning()) == [(keeper, {"first": True})]
    assert len(await db.async_fetch_cycles_for_relearn(days=2000)) == 1
    assert await db.async_finish_cycle_learning(keeper, {"n": 1}, {"n": 1})
    with freeze_time("2026-12-01"):
        assert (await db.async_run_maintenance(cycle_retention_days=1, vacuum=False))["cycles_deleted"] == 1
    assert not await db.async_cycle_learning_absorbed(second["start_ts"])


async def test_retention_defers_unconsumed_canonical_rows_and_keeps_features(db):
    earlier = _rec(START - 3 * 86400)
    old = await db.async_insert_cycle(earlier)
    saved, _ = await db.async_insert_cycle_with_learning(_rec(START), {"first": True})
    await db.async_insert_features(saved, [0.0] * 19)
    with freeze_time("2026-12-01"):
        result = await db.async_run_maintenance(cycle_retention_days=1, vacuum=False)
        assert result["cycles_deleted"] == 1 and old != saved
        assert await db.async_pending_cycle_learning() == [(saved, {"first": True})]
        async with db._require().execute("SELECT cycle_id FROM features") as cur:
            assert [r[0] for r in await cur.fetchall()] == [saved]
        assert await db.async_finish_cycle_learning(saved, {"n": 1}, {"n": 1})
        retry = await db.async_run_maintenance(cycle_retention_days=1, vacuum=False)
    assert retry["cycles_deleted"] == 1 and not await db.async_pending_cycle_learning()
    assert await db.async_get_model_state("baseline_state") == {"n": 1}


async def test_old_schema_adds_empty_receipts_without_guessing_history(db):
    old_id = await db.async_insert_cycle(_rec(START))
    await db._require().execute("DROP TABLE absorbed_cycle_starts")
    await db._require().commit()
    await db.async_close()
    await db.async_open()
    await db.async_initialize()
    assert (await db.async_get_cycle_by_start_ts(START))["id"] == old_id
    assert not await db.async_cycle_learning_absorbed(START)
    assert not await db.async_cycle_learning_absorbed(START + 60)


async def test_existing_keeper_receipts_are_reparented_and_pending_victim_is_protected(db):
    oldest = _rec(START, cop_sample_count=4)
    survivor = await db.async_insert_cycle(oldest)
    later = _rec(oldest["end_ts"] + 1800, cop_sample_count=4)
    victim, _ = await db.async_insert_cycle_with_learning(later, {"pending": True})
    newest = _rec(later["end_ts"] + 30, cop_sample_count=4)
    assert (await db.async_insert_cycle_with_learning(newest, {}))[1] == 1
    conn = db._require()
    assert await db._apply_merge(survivor, START, newest["end_ts"], [victim], conn=conn) == 0
    assert (await db.async_pending_cycle_learning()) == [(victim, {"pending": True})]
    assert await db.async_finish_cycle_learning(victim, {}, {})
    assert await db._apply_merge(survivor, START, newest["end_ts"], [victim], conn=conn) == 1
    await conn.commit()
    assert await db.async_cycle_learning_absorbed(newest["start_ts"])
    async with conn.execute("SELECT keeper_cycle_id FROM absorbed_cycle_starts") as cur:
        assert [r[0] for r in await cur.fetchall()] == [survivor]


async def test_pending_day_does_not_hold_unrelated_later_days_or_shrink_archives(db):
    oldest, _ = await db.async_insert_cycle_with_learning(_rec(START), {"version": 999})
    same_day = _rec(START + 7200)
    later_day = _rec(START + 86400)
    assert await db.async_insert_cycle(same_day)
    assert await db.async_insert_cycle(later_day)
    with freeze_time("2026-12-01"):
        assert (await db.async_run_maintenance(cycle_retention_days=1, vacuum=False))["cycles_deleted"] == 2
        assert await db.async_pending_cycle_learning() == [(oldest, {"version": 999})]
        query = "SELECT * FROM daily_summary ORDER BY day, mode"
        archived = [tuple(row) for row in await db._require().execute_fetchall(query)]
        assert [(row[0], row[1]) for row in await db._require().execute_fetchall(
            "SELECT cycles, total_duration_s FROM daily_summary WHERE mode='heating' ORDER BY day"
        )] == [(2, 5400), (1, 2700)]
        assert await db.async_finish_cycle_learning(oldest, {}, {})
        assert (await db.async_run_maintenance(cycle_retention_days=1, vacuum=False))["cycles_deleted"] == 1
        assert [tuple(row) for row in await db._require().execute_fetchall(query)] == archived
