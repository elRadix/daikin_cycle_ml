"""Model-state contention during native control journal activity."""

import asyncio
import sqlite3
from contextlib import closing
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml.storage import db as storage
from custom_components.daikin_cycle_ml.storage.db import CycleDB


async def test_ordered_retry_after_writer_contention(tmp_path, monkeypatch, freezer):
    db = CycleDB(tmp_path / "test.sqlite", journal_mode="wal")
    await db.async_open()
    try:
        await db.async_initialize()
        conn = db._require()
        await conn.execute("PRAGMA busy_timeout=0")
        # #1557: other saves use a writer of their own. The shared connection and
        # its retry are for a caller that already has a transaction open.
        await conn.execute("BEGIN")
        with closing(sqlite3.connect(db.path)) as journal:
            journal.execute("BEGIN IMMEDIATE")
            is_locked = storage._is_locked
            queued = []

            def release_on_conflict(error):
                assert is_locked(error)
                journal.commit()
                queued.append(asyncio.create_task(db.async_set_model_state("counter", 2)))
                return True

            monkeypatch.setattr(storage, "_is_locked", release_on_conflict)
            await db.async_set_model_state("counter", 1)
            assert len(queued) == 1
            await queued[0]
            assert await db.async_get_model_state("counter") == 2
    finally:
        await db.async_close()


@pytest.mark.parametrize(
    "failure,expected", [("database is locked", 2), ("disk full", 1), ("commit", 1)]
)
async def test_no_retry_after_commit_or_non_lock_error(failure, expected):
    db = CycleDB(":memory:")
    db._conn = conn = AsyncMock()
    method = conn.commit if failure == "commit" else conn.execute
    method.side_effect = sqlite3.OperationalError(
        "database is locked" if failure == "commit" else failure
    )
    with pytest.raises(sqlite3.OperationalError):
        await db.async_set_model_state("counter", 1)
    assert conn.execute.await_count == expected
    assert conn.commit.await_count == int(failure == "commit")
