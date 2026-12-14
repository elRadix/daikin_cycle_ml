"""Forward-only journal storage; all tests use isolated SQLite files."""

import asyncio
import sqlite3

import pytest

from custom_components.daikin_cycle_ml.const import MODEL_STATE_ADAPTIVE
from tests.test_443_ml_v2_wiring import _rec
from tests.test_443_ml_v2_wiring import db as db

START = 1767952800.0


async def test_new_canonical_cycle_is_recoverable_after_commit_and_reopen(db):
    fitted = {"cop_avg": 4.0, "lwt_avg": 32.0, "off_s": 0}
    assert await db.async_insert_cycle(_rec(START - 7200))  # deliberately not enrolled

    async def cancel_after_raw_commit():
        await db.async_insert_cycle_with_learning(_rec(START), fitted)
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await cancel_after_raw_commit()
    await db.async_close()
    await db.async_open()
    raw = await db.async_get_cycle_by_start_ts(START)
    cid = raw["id"]
    assert await db.async_pending_cycle_learning() == [(cid, fitted)]
    assert await db.async_insert_cycle_with_learning(_rec(START), fitted) == (None, 0)
    assert await db.async_finish_cycle_learning(cid, {"n": 1}, {"n": 1})
    assert not await db.async_finish_cycle_learning(cid, {"n": 2}, {"n": 2})
    assert await db.async_pending_cycle_learning() == []
    assert await db.async_get_model_state("baseline_state") == {"n": 1}
    assert await db.async_get_model_state(MODEL_STATE_ADAPTIVE) == {"n": 1}


async def test_failed_pair_keeps_both_prior_values_and_pending_row(db):
    cid, _ = await db.async_insert_cycle_with_learning(_rec(START), {"off_s": 0})
    for key in ("baseline_state", MODEL_STATE_ADAPTIVE):
        await db.async_set_model_state(key, {"n": 1})
    conn = db._require()
    await conn.execute(f"""
        CREATE TRIGGER reject_adaptive BEFORE INSERT ON model_state
        WHEN NEW.key = '{MODEL_STATE_ADAPTIVE}' BEGIN
            SELECT RAISE(FAIL, 'test adaptive failure');
        END
    """)
    await conn.commit()
    with pytest.raises(sqlite3.IntegrityError, match="test adaptive failure"):
        await db.async_finish_cycle_learning(cid, {"n": 2}, {"n": 2})
    assert await db.async_pending_cycle_learning() == [(cid, {"off_s": 0})]
    assert await db.async_get_model_state("baseline_state") == {"n": 1}
    assert await db.async_get_model_state(MODEL_STATE_ADAPTIVE) == {"n": 1}


async def test_merge_transient_and_deleted_cycle_cannot_enroll_extra_learning(db):
    first = _rec(START, cop_sample_count=4)
    cid, _ = await db.async_insert_cycle_with_learning(first, {"first": True})
    second = _rec(first["end_ts"] + 30, cop_sample_count=4)
    _, absorbed = await db.async_insert_cycle_with_learning(second, {"absorbed": True})
    assert absorbed == 1
    assert await db.async_get_cycle_by_start_ts(second["start_ts"]) is None
    tid, absorbed = await db.async_insert_cycle_with_learning(_rec(START + 7200, is_transient=True), {})
    assert tid is not None and not absorbed
    assert await db.async_pending_cycle_learning() == [(cid, {"first": True})]
    # The retention path DELETEs canonical cycles on the FK-enabled main connection.
    conn = db._require()
    await conn.execute("DELETE FROM cycles WHERE id=?", (cid,))
    await conn.commit()
    assert await db.async_pending_cycle_learning() == []


async def test_failed_enrollment_does_not_commit_raw_cycle(db):
    with pytest.raises(ValueError):
        await db.async_insert_cycle_with_learning(_rec(START), {"bad": float("nan")})
    assert await db.async_get_cycle_by_start_ts(START) is None


async def test_existing_database_upgrades_without_enrolling_history(db):
    cid = await db.async_insert_cycle(_rec(START))
    await db.async_set_model_state("baseline_state", {"retain": True})
    conn = db._require()
    await conn.execute("DROP TABLE pending_cycle_learning")
    await conn.commit()
    await db.async_close()
    await db.async_open()
    await db.async_initialize()
    assert await db.async_pending_cycle_learning() == []
    assert (await db.async_get_cycle_by_start_ts(START))["id"] == cid
    assert await db.async_get_model_state("baseline_state") == {"retain": True}
    await db.async_initialize()
    assert await db.async_pending_cycle_learning() == []


async def test_in_memory_database_cannot_claim_durable_enrollment():
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    memory = CycleDB(":memory:")
    await memory.async_initialize()
    try:
        assert not memory.supports_cycle_learning_journal
        with pytest.raises(ValueError, match="requires a durable SQLite database"):
            await memory.async_insert_cycle_with_learning(_rec(START), {})
        assert await memory.async_get_cycle_by_start_ts(START) is None
    finally:
        await memory.async_close()
