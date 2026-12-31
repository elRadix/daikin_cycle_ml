"""#1975: COP retention and schema checks do not upgrade a stale WAL reader."""
import sqlite3

from custom_components.daikin_cycle_ml.storage.db import CycleDB


async def test_cop_retention_with_stale_shared_cursor(tmp_path):
    db = CycleDB(str(tmp_path / "cop.db"), journal_mode="wal")
    await db.async_initialize()
    try:
        conn = db._require()
        await conn.executemany("INSERT INTO cop_samples(ts,cop) VALUES (?,?)", [(1, 3), (2, 4), (100, 5)])
        await conn.executemany("INSERT INTO dhw_cop_meter_gaps VALUES (?)", [(1,), (2,), (100,)])
        await conn.commit()
        async with conn.execute("SELECT ts FROM cop_samples ORDER BY ts") as reader:
            assert (await reader.fetchone())[0] == 1
            with sqlite3.connect(db.path) as writer:
                writer.execute("INSERT INTO cop_samples(ts,cop) VALUES (101,6)")
            await db.async_ensure_cop_samples_table()
            assert await db._async_prune_cop_samples(50) == 2
        async with conn.execute("SELECT ts FROM cop_samples ORDER BY ts") as cur:
            assert [r[0] for r in await cur.fetchall()] == [100, 101]
        async with conn.execute("SELECT ts FROM dhw_cop_meter_gaps") as cur:
            assert [r[0] for r in await cur.fetchall()] == [100]
        assert not conn.in_transaction
    finally:
        await db.async_close()

