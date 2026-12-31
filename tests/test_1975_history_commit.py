"""#1975: actual tank history commit, recovery and observed ownership fences."""
import asyncio
import sqlite3
import pytest
import aiosqlite

from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_1975_history_binding import V2, _coord
from tests.test_v2_ha_lifecycle_e2e import _set_v2_entities

NOW=1_800_000_000.0

async def setup(hass,tmp_path,monkeypatch):
    _set_v2_entities(hass)
    hass.states.async_set(V2,"48",{"unit_of_measurement":"°C"})
    hass.states.async_set("sensor.althermasensors","Online",{ATTR_DHW_TANK_TEMP:65})
    c=_coord(hass,{"source_type":"auto"})
    c._source_resolution={"chosen":"monolithic"}
    assert du.history_entity(hass,c)==("sensor.althermasensors",True)
    db=CycleDB(str(tmp_path/"proto.db"),journal_mode="wal")
    await db.async_initialize()
    c.db=db
    await ds.migrate_v36(db._require())
    u=du.DhwUsage(hass,c)
    async def points(*_):
        temp=65 if c._source_resolution["chosen"]=="monolithic" else 48
        return [(NOW-120,temp),(NOW-60,temp)]
    monkeypatch.setattr(du,"_recorder_points",points)
    return c,db,u

def check_file(path):
    with sqlite3.connect(path) as reader:
        return reader.execute("SELECT ts,temp,flags FROM dhw_tank_samples_visible ORDER BY ts").fetchall(),reader.execute("SELECT * FROM dhw_tank_samples ORDER BY ts").fetchall()

@pytest.mark.parametrize("phase",["before","after"])
async def test_real_ha_source_switch_awaiting_actual_commit(hass,tmp_path,monkeypatch,phase):
    c,db,u=await setup(hass,tmp_path,monkeypatch)
    reached=asyncio.Event()
    release=asyncio.Event()
    shared=db._require()
    real=aiosqlite.Connection.commit
    intercepted=False
    async def commit(conn):
        nonlocal intercepted
        if conn is not shared and not intercepted:
            intercepted=True
            if phase=="after":
                await real(conn)
            reached.set()
            await release.wait()
            if phase=="before":
                await real(conn)
            return
        await real(conn)
    try:
        with monkeypatch.context() as m:
            m.setattr(aiosqlite.Connection,"commit",commit)
            task=asyncio.create_task(u._maybe_backfill(NOW))
            await asyncio.wait_for(reached.wait(),timeout=3)
            visible,raw=await asyncio.to_thread(check_file,db.path)
            assert visible==[]
            if phase=="after":
                # Direct in-place downgrade is unsupported; new readers never see pending.
                assert len(raw)==2
            else:
                assert raw==[]
            c._source_resolution={"chosen":"individual"}
            assert du.history_entity(hass,c)==(V2,False)
            release.set()
            assert not await task
        assert intercepted
        visible,raw=await asyncio.to_thread(check_file,db.path)
        assert not visible and not raw
        marker=await db.async_get_model_state(ds.BACKFILL_MARKER)
        assert marker["completed"] is False and marker["reason"]=="source_changed"
        # Reload storage and retry with new source. No old rows are lost/retained.
        await db.async_close()
        db2=CycleDB(db.path,journal_mode="wal")
        await db2.async_initialize()
        c.db=db2
        try:
            u2=du.DhwUsage(hass,c)
            assert await u2._maybe_backfill(NOW+du.BACKFILL_RETRY_S+1)
            assert all(row[1]==48 for row in await ds.fetch(db2._require(),0))
            marker=await db2.async_get_model_state(ds.BACKFILL_MARKER)
            assert marker["completed"] and marker["entity"]==V2
        finally:
            await db2.async_close()
    finally:
        release.set()
        await db.async_close()

async def test_real_commit_cancellation_preserves_identical_live_observation(hass,tmp_path,monkeypatch):
    c,db,u=await setup(hass,tmp_path,monkeypatch)
    reached=asyncio.Event()
    release=asyncio.Event()
    shared=db._require()
    real=aiosqlite.Connection.commit
    intercepted=False
    async def commit(conn):
        nonlocal intercepted
        if conn is not shared and not intercepted:
            intercepted=True
            await real(conn)
            reached.set()
            await release.wait()
            return
        await real(conn)
    try:
        with monkeypatch.context() as m:
            m.setattr(aiosqlite.Connection,"commit",commit)
            task=asyncio.create_task(u._maybe_backfill(NOW))
            await asyncio.wait_for(reached.wait(),timeout=3)
            visible,raw=await asyncio.to_thread(check_file,db.path)
            assert not visible and len(raw)==2
            one=raw[0]
            await ds.insert_live(db.path,one,lambda _: None,[])
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        visible,raw=await asyncio.to_thread(check_file,db.path)
        assert visible==raw==[one]
        assert not await db.async_get_model_state(ds.BACKFILL_MARKER)
    finally:
        release.set()
        await db.async_close()


async def test_crash_recovery_precedes_any_reader_and_backup_restore(tmp_path):
    import shutil
    from custom_components.daikin_cycle_ml.storage import dhw_history_journal as journal
    path = tmp_path / "recovery.db"
    db = CycleDB(str(path), journal_mode="wal")
    await db.async_initialize()
    try:
        # Legacy file, exact user table shape, before journal migration.
        conn = db._require()
        await conn.execute(ds.DDL)
        await conn.execute("INSERT INTO dhw_tank_samples VALUES (1,48,0),(2,49,4)")
        await conn.commit()
        backup = tmp_path / "pre-upgrade.db"
        def make_backup():
            with sqlite3.connect(path) as old, sqlite3.connect(backup) as dest:
                old.backup(dest)
        await asyncio.to_thread(make_backup)
        await ds.migrate_v36(conn)
        # Process interruption after actual canonical commit and before validation.
        async with aiosqlite.connect(path) as writer:
            await writer.execute("BEGIN IMMEDIATE")
            assert await journal._stage(writer, ([(1,65,4),(2,65,4),(3,66,4)],), "crash", repair=True) == [2]
            await writer.commit()
        assert await ds.fetch(conn,0) == [(1,48,0),(2,49,4)]
        # Concurrent exact observed update supersedes quarantine ownership.
        await ds.insert_live(str(path),(3,66,4),lambda _:None,[])
        assert await ds.fetch(conn,0) == [(1,48,0),(2,49,4),(3,66,4)]
    finally:
        await db.async_close()
    reopened = CycleDB(str(path), journal_mode="wal")
    await reopened.async_initialize()  # before DHW setup/migrate_v36
    try:
        assert await ds.fetch(reopened._require(),0) == [(1,48,0),(2,49,4),(3,66,4)]
        async with reopened._require().execute("SELECT COUNT(*) FROM dhw_history_pending") as cur:
            assert (await cur.fetchone())[0] == 0
        assert await reopened.async_integrity_check()
    finally:
        await reopened.async_close()
    # Supported rollback restores the pre-upgrade backup, not current raw file.
    restored = tmp_path / "restored.db"
    await asyncio.to_thread(shutil.copyfile,backup,restored)
    with sqlite3.connect(restored) as legacy:
        assert legacy.execute("SELECT * FROM dhw_tank_samples ORDER BY ts").fetchall() == [(1,48,0),(2,49,4)]
        assert [r[1] for r in legacy.execute("PRAGMA table_info(dhw_tank_samples)")] == ["ts","temp","flags"]
        assert legacy.execute("SELECT 1 FROM sqlite_master WHERE name='dhw_history_pending'").fetchone() is None
        legacy.execute("INSERT INTO dhw_tank_samples VALUES (3,55,4)")
        legacy.execute("INSERT INTO dhw_tank_samples VALUES (3,56,4) ON CONFLICT(ts) DO UPDATE SET temp=excluded.temp")
        assert legacy.execute("SELECT temp FROM dhw_tank_samples WHERE ts=3").fetchone() == (56,)


@pytest.mark.parametrize("kind", ["prefill", "repair"])
async def test_commit_boundary_preserves_prefill_and_repair_markers(hass,tmp_path,monkeypatch,kind):
    from unittest.mock import AsyncMock
    from custom_components.daikin_cycle_ml.dhw_history_prefill import MARKER as PREFILL
    from custom_components.daikin_cycle_ml.dhw_history_repair import MARKER as REPAIR
    c,db,u=await setup(hass,tmp_path,monkeypatch)
    shared=db._require()
    await db.async_set_model_state(ds.BACKFILL_MARKER,{"completed":True,"entity":c.source_entity,"attribute":True})
    original = [(NOW-120,40,0),(NOW-60,40,0)] if kind=="repair" else []
    if original:
        await ds.insert(shared,original)
    marker={"completed":False,"from_ts":NOW-120,"to_ts":NOW-60,"removed":0} if kind=="repair" else {"completed":True}
    await db.async_set_model_state(REPAIR,marker)
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_history_prefill._matching_statistics",AsyncMock(return_value=[]))
    reached=asyncio.Event()
    release=asyncio.Event()
    real=aiosqlite.Connection.commit
    intercepted=False
    async def commit(conn):
        nonlocal intercepted
        if conn is not shared and not intercepted:
            intercepted=True
            await real(conn)
            reached.set()
            await release.wait()
            return
        await real(conn)
    try:
        with monkeypatch.context() as m:
            m.setattr(aiosqlite.Connection,"commit",commit)
            task=asyncio.create_task((u.repair if kind=="repair" else u.prefill).async_run(NOW))
            await asyncio.wait_for(reached.wait(),timeout=3)
            assert await ds.fetch(shared,0)==original
            c._source_resolution={"chosen":"individual"}
            release.set()
            assert not await task
        assert intercepted and await ds.fetch(shared,0)==original
        assert await db.async_get_model_state(REPAIR)==marker
        assert await db.async_get_model_state(PREFILL) is None
        async with shared.execute("SELECT COUNT(*) FROM dhw_history_pending") as cur:
            assert (await cur.fetchone())[0]==0
    finally:
        release.set()
        await db.async_close()


async def test_pending_history_readers_hide_rows_and_retention_does_not_resurrect(tmp_path):
    from custom_components.daikin_cycle_ml.storage import dhw_history_journal as journal
    db=CycleDB(str(tmp_path/"readers.db"),journal_mode="wal")
    await db.async_initialize()
    try:
        conn=db._require()
        await ds.migrate_v36(conn)
        await ds.insert(conn,[(1,35,0),(2,40,4),(3,45,16)])
        async with aiosqlite.connect(db.path) as writer:
            await writer.execute("BEGIN IMMEDIATE")
            assert await journal._stage(writer, ([(1,65,4),(3,66,4),(4,67,4)],),"readers",repair=True)==[3]
            await writer.commit()
        assert await ds.fetch(conn,0)==[(1,35,0),(2,40,4),(3,45,16)]
        assert await ds.stats(conn)=={"rows":3,"first_ts":1,"last_ts":3}
        assert await ds.last_at_or_above(conn,60) is None
        assert await ds.unobserved_span(conn)==(1,3)
        await ds.insert_live(db.path,(1,36,0),lambda _:None,[])
        await ds.insert_live(db.path,(2,67,0),lambda _:None,[])
        await ds.insert_live(db.path,(4,67,4),lambda _:None,[])
        assert await ds.prune(conn,2)==1
        await journal.recover_pending(conn)
        assert await ds.fetch(conn,0)==[(2,40,4),(3,45,16),(4,67,4)]
        plan=await conn.execute_fetchall("EXPLAIN QUERY PLAN SELECT ts,temp,flags FROM dhw_tank_samples_visible WHERE ts>=? ORDER BY ts",(1,))
        assert "SEARCH s USING INTEGER PRIMARY KEY" in " ".join(str(tuple(r)) for r in plan)
        assert "SEARCH p USING INTEGER PRIMARY KEY" in " ".join(str(tuple(r)) for r in plan)
    finally:
        await db.async_close()


async def test_legacy_ddl_only_is_readable_but_incomplete_quarantine_fails_closed(tmp_path):
    from custom_components.daikin_cycle_ml.storage import dhw_history_journal as journal
    path=tmp_path/"legacy-only.db"
    async with aiosqlite.connect(path) as conn:
        await conn.execute(ds.DDL)
        await conn.execute("INSERT INTO dhw_tank_samples VALUES (1,48,4)")
        await conn.commit()
        assert await ds.fetch(conn,0)==[(1,48,4)]
        await ds.insert_live(str(path),(2,49,4),lambda _:None,[])
        assert await ds.fetch(conn,0)==[(1,48,4),(2,49,4)]
        await conn.execute(journal.JOURNAL)
        await conn.commit()
        with pytest.raises(sqlite3.DatabaseError,match="incomplete DHW"):
            await ds.fetch(conn,0)
        with pytest.raises(sqlite3.DatabaseError,match="incomplete DHW"):
            await ds.insert_live(str(path),(3,50,4),lambda _:None,[])
        assert not await ds.migrate_v36(conn)
        assert await ds.fetch(conn,0)==[(1,48,4),(2,49,4)]
        assert not await ds.migrate_v36(conn)
        # Missing ownership trigger is also an incomplete quarantine, not
        # permission to expose or overwrite potentially pending observations.
        await conn.execute("DROP TRIGGER dhw_history_pending_update")
        await conn.commit()
        with pytest.raises(sqlite3.DatabaseError,match="incomplete DHW"):
            await ds.fetch(conn,0)
        with pytest.raises(sqlite3.DatabaseError,match="incomplete DHW"):
            await ds.insert_live(str(path),(3,50,4),lambda _:None,[])
        assert not await ds.migrate_v36(conn)
        assert await ds.fetch(conn,0)==[(1,48,4),(2,49,4)]


async def test_repair_duplicate_rows_keep_observed_precedence(tmp_path):
    db=CycleDB(str(tmp_path/"duplicate.db"),journal_mode="wal")
    await db.async_initialize()
    try:
        conn=db._require()
        await ds.migrate_v36(conn)
        await ds.insert(conn,[(1,30,2)])
        assert await ds.restore_bound_history(db.path,[(1,40,0),(1,41,4),(1,42,0),(2,45,4),(2,46,16)],lambda:True)==5
        assert await ds.fetch(conn,0)==[(1,41,6),(2,45,4)]
    finally:
        await db.async_close()


async def test_active_import_blocks_competing_import_and_reload_recovery(tmp_path,monkeypatch):
    from custom_components.daikin_cycle_ml.storage import dhw_history_journal as journal
    db=CycleDB(str(tmp_path/"active.db"),journal_mode="wal")
    await db.async_initialize()
    try:
        conn=db._require()
        await ds.migrate_v36(conn)
        reached=asyncio.Event()
        release=asyncio.Event()
        real=aiosqlite.Connection.commit
        intercepted=False
        async def commit(writer):
            nonlocal intercepted
            if writer is not conn and not intercepted:
                intercepted=True
                await real(writer)
                reached.set()
                await release.wait()
                return
            await real(writer)
        selected=True
        def current():
            return selected
        with monkeypatch.context() as m:
            m.setattr(aiosqlite.Connection,"commit",commit)
            task=asyncio.create_task(ds.insert_history(db.path,[(1,65,4)],[],current))
            await asyncio.wait_for(reached.wait(),timeout=3)
            assert await ds.fetch(conn,0)==[]
            assert await ds.insert_history(db.path,[(2,48,4)],[],lambda:True) is None
            async with aiosqlite.connect(db.path) as reader:
                recovery=asyncio.create_task(journal.recover_pending(reader,path=db.path))
                await asyncio.sleep(0)
                assert not recovery.done()
                selected=False
                release.set()
                assert await task is None
                await recovery
        assert await ds.fetch(conn,0)==[]
    finally:
        release.set()
        await db.async_close()


async def test_recovery_failure_rolls_back_without_exposing_pending_rows(tmp_path):
    from custom_components.daikin_cycle_ml.storage import dhw_history_journal as journal
    db=CycleDB(str(tmp_path/"recovery_failure.db"),journal_mode="wal")
    await db.async_initialize()
    try:
        conn=db._require()
        await ds.migrate_v36(conn)
        await ds.insert(conn,[(1,40,0)])
        async with aiosqlite.connect(db.path) as writer:
            await writer.execute("BEGIN IMMEDIATE")
            await journal._stage(writer, ([(1,65,4),(2,66,4)],),"failed",repair=True)
            await writer.commit()
        await conn.execute("CREATE TRIGGER fail_restore BEFORE INSERT ON dhw_tank_samples "
                           "WHEN NEW.temp=40 BEGIN SELECT RAISE(ABORT,'restore interrupted'); END")
        await conn.commit()
        with pytest.raises(sqlite3.IntegrityError,match="restore interrupted"):
            await journal.recover_pending(conn)
        assert not conn.in_transaction
        assert await ds.fetch(conn,0)==[(1,40,0)]
        async with conn.execute("SELECT COUNT(*) FROM dhw_history_pending") as cur:
            assert (await cur.fetchone())[0]==2
        await conn.execute("DROP TRIGGER fail_restore")
        await conn.commit()
        await journal.recover_pending(conn)
        assert await ds.fetch(conn,0)==[(1,40,0)]
        assert [tuple(row) for row in await conn.execute_fetchall("SELECT ts,temp,flags FROM dhw_tank_samples")]==[(1,40,0)]
        async with conn.execute("SELECT COUNT(*) FROM dhw_history_pending") as cur:
            assert (await cur.fetchone())[0]==0
    finally:
        await db.async_close()


@pytest.mark.parametrize("failure",[asyncio.CancelledError,RuntimeError])
async def test_postcommit_binding_exception_recovers_pending_rows(tmp_path,failure):
    db=CycleDB(str(tmp_path/"binding_failure.db"),journal_mode="wal")
    await db.async_initialize()
    try:
        conn=db._require()
        await ds.migrate_v36(conn)
        calls=0
        def current():
            nonlocal calls
            calls+=1
            if calls==3:
                raise failure("binding invalidated after commit")
            return True
        with pytest.raises(failure):
            await ds.insert_history(db.path,[(1,65,4)],[(2,66,16)],current)
        assert calls==3 and await ds.fetch(conn,0)==[]
        async with conn.execute("SELECT COUNT(*) FROM dhw_history_pending") as cur:
            assert (await cur.fetchone())[0]==0
        assert await ds.insert_history(db.path,[(1,48,4)],[],lambda:True)==(1,0)
    finally:
        await db.async_close()


async def test_actual_commit_rejects_aba_learning_epoch(hass,tmp_path,monkeypatch):
    c,db,u=await setup(hass,tmp_path,monkeypatch)
    u.forecast_evidence.state={"generation":1}
    reached=asyncio.Event()
    release=asyncio.Event()
    shared=db._require()
    real=aiosqlite.Connection.commit
    intercepted=False
    async def commit(conn):
        nonlocal intercepted
        if conn is not shared and not intercepted:
            intercepted=True
            await real(conn)
            reached.set()
            await release.wait()
            return
        await real(conn)
    try:
        with monkeypatch.context() as m:
            m.setattr(aiosqlite.Connection,"commit",commit)
            task=asyncio.create_task(u._maybe_backfill(NOW))
            await asyncio.wait_for(reached.wait(),timeout=3)
            # Same selected probe after A->B->A, but changed learning journal epoch.
            u.forecast_evidence.state={"generation":3}
            assert du.history_entity(hass,c)==("sensor.althermasensors",True)
            release.set()
            assert not await task
        assert await ds.fetch(shared,0)==[]
        marker=await db.async_get_model_state(ds.BACKFILL_MARKER)
        assert marker["completed"] is False and marker["reason"]=="source_changed"
    finally:
        release.set()
        await db.async_close()


@pytest.mark.parametrize("crash",[False,True])
async def test_actual_marker_commit_is_bound_to_source_and_epoch(hass,tmp_path,monkeypatch,crash):
    c,db,u=await setup(hass,tmp_path,monkeypatch)
    u.forecast_evidence.state={"generation":1}
    reached=asyncio.Event()
    release=asyncio.Event()
    real_commit=aiosqlite.Connection.commit
    real_save=db.async_set_model_state
    marking=False
    intercepted=False
    async def save(key,value):
        nonlocal marking
        marking=key==ds.BACKFILL_MARKER and value.get("completed")
        try:
            return await real_save(key,value)
        finally:
            marking=False
    async def commit(conn):
        nonlocal intercepted
        if marking and not intercepted:
            intercepted=True
            await real_commit(conn)
            reached.set()
            await release.wait()
            return
        await real_commit(conn)
    try:
        with monkeypatch.context() as m:
            m.setattr(db,"async_set_model_state",save)
            m.setattr(aiosqlite.Connection,"commit",commit)
            task=asyncio.create_task(u._maybe_backfill(NOW))
            await asyncio.wait_for(reached.wait(),timeout=3)
            # Canonical data was accepted under the old source before marker commit.
            prior=await ds.fetch(db._require(),0)
            assert len(prior)==2 and all(r[1]==65 for r in prior)
            c._source_resolution={"chosen":"individual"}
            u.forecast_evidence.state={"generation":2}
            if crash:
                task.cancel()
            release.set()
            if crash:
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                assert not await task
        marker=await db.async_get_model_state(ds.BACKFILL_MARKER)
        assert marker["binding"]=={"entity":"sensor.althermasensors","attribute":True,"generation":1}
        assert du.history_marker_status(marker,du.history_binding(u)) is False
        assert marker["completed"] is crash
        assert await ds.fetch(db._require(),0)==prior
        # The persisted old completion must not suppress the replacement retry.
        await db.async_close()
        newdb=CycleDB(db.path,journal_mode="wal")
        await newdb.async_initialize()
        c.db=newdb
        try:
            u2=du.DhwUsage(hass,c)
            u2.forecast_evidence.state={"generation":2}
            # Same timestamps are already valid source A history: no B receipt.
            interval=du.BACKFILL_RETRY_S
            monkeypatch.setattr(du,"BACKFILL_RETRY_S",0)
            assert not await u2._maybe_backfill(NOW)
            marker=await newdb.async_get_model_state(ds.BACKFILL_MARKER)
            assert not marker["completed"] and marker["reason"]=="history_already_bound"
            assert marker["binding"]=={"entity":"sensor.althermasensors","attribute":True,"generation":1}
            assert await ds.fetch(newdb._require(),0)==prior
            # A bound incomplete receipt must also inhibit B repair/prefill,
            # even if a legacy repair marker otherwise said complete.
            from custom_components.daikin_cycle_ml.dhw_history_prefill import MARKER as PREFILL
            from custom_components.daikin_cycle_ml.dhw_history_repair import MARKER as REPAIR
            pending={"completed":False,"from_ts":NOW-120,"to_ts":NOW-60,"removed":0}
            await newdb.async_set_model_state(REPAIR,pending)
            assert not await u2.repair.async_run(NOW)
            assert await newdb.async_get_model_state(REPAIR)==pending
            await newdb.async_set_model_state(REPAIR,{"completed":True})
            assert not await u2.prefill.async_run(NOW)
            assert await newdb.async_get_model_state(PREFILL) is None
            assert await ds.fetch(newdb._require(),0)==prior
            monkeypatch.setattr(du,"BACKFILL_RETRY_S",interval)
            # Normal bounded retry: no reimport before the retry interval.
            assert not await u2._maybe_backfill(NOW+1)
            assert (await newdb.async_get_model_state(ds.BACKFILL_MARKER))==marker
            async def new_points(*_):
                return [(NOW-120,48),(NOW-60,48),(NOW+60,48)]
            monkeypatch.setattr(du,"_recorder_points",new_points)
            # Partial gaps are not a license to import a different probe into
            # the untagged history table. New live observations still train.
            assert not await u2._maybe_backfill(NOW+interval+1)
            marker=await newdb.async_get_model_state(ds.BACKFILL_MARKER)
            assert not marker["completed"] and marker["reason"] == "history_already_bound"
            assert marker["binding"]=={"entity":"sensor.althermasensors","attribute":True,"generation":1}
            assert await ds.fetch(newdb._require(),0)==prior
        finally:
            await newdb.async_close()
    finally:
        release.set()
        await db.async_close()


@pytest.mark.parametrize("saved,generation,source,expected",[
    (None,None,"same",True),(None,0,"same",True),(None,1,"same",True),(None,2,"same",False),
    (0,1,"same",True),(1,None,"same",None),(1,1,"same",True),(1,0,"same",False),
    (1,3,"same",False),(1,1,"other",False),(1,1,"unknown",None),
    ("bad",1,"same",False),(False,1,"same",False),(1,False,"same",False),(-1,1,"same",False),(1,-1,"same",False),
])
async def test_bound_bootstrap_receipt_roundtrips_disk_and_never_waives_established_epoch(tmp_path,saved,generation,source,expected):
    path=tmp_path/"marker.db"
    db=CycleDB(str(path),journal_mode="wal")
    await db.async_initialize()
    try:
        await db.async_set_model_state(ds.BACKFILL_MARKER,{"completed":True,"binding":{"entity":"sensor.a","attribute":False,"generation":saved}})
    finally:
        await db.async_close()
    reopened=CycleDB(str(path),journal_mode="wal")
    await reopened.async_initialize()
    try:
        marker=await reopened.async_get_model_state(ds.BACKFILL_MARKER)
        found=None if source=="unknown" else ("sensor.a" if source=="same" else "sensor.b",False)
        assert du.history_marker_status(marker,(found,generation)) is expected
        assert du.history_marker_status({"completed":True},(found,generation)) is True
        assert du.history_marker_status({"completed":False},(found,generation)) is False
        assert du.history_marker_status({"completed":True,"binding":"corrupt"},(found,generation)) is False
        assert du.history_marker_status({"completed":True,"binding":{"entity":"sensor.a","attribute":0,"generation":1}},(("sensor.a",False),1)) is False
    finally:
        await reopened.async_close()



async def test_same_probe_zero_insert_can_complete_existing_valid_history(hass,tmp_path,monkeypatch):
    c,db,u=await setup(hass,tmp_path,monkeypatch)
    u.forecast_evidence.state={"generation":1}
    try:
        # Valid already accepted A rows; a partial marker can be retried once.
        await ds.insert(db._require(), [(NOW-120,65,0),(NOW-60,65,0)])
        await db.async_set_model_state(ds.BACKFILL_MARKER, {"completed":False,"binding":{
            "entity":"sensor.althermasensors","attribute":True,"generation":1}})
        assert not await u._maybe_backfill(NOW)
        marker=await db.async_get_model_state(ds.BACKFILL_MARKER)
        assert marker["completed"] and marker["rows"]==0
        assert marker["binding"]=={"entity":"sensor.althermasensors","attribute":True,"generation":1}
        assert await ds.fetch(db._require(),0)==[(NOW-120,65,0),(NOW-60,65,0)]
    finally:
        await db.async_close()


@pytest.mark.parametrize("kind",["prefill","repair"])
async def test_prefill_repair_marker_commit_does_not_confirm_replacement(hass,tmp_path,monkeypatch,kind):
    from unittest.mock import AsyncMock
    from custom_components.daikin_cycle_ml.dhw_history_prefill import MARKER as PREFILL
    from custom_components.daikin_cycle_ml.dhw_history_repair import MARKER as REPAIR
    from custom_components.daikin_cycle_ml.engine.dhw_hourly import Row
    c,db,u=await setup(hass,tmp_path,monkeypatch)
    u.forecast_evidence.state={"generation":1}
    shared=db._require()
    await db.async_set_model_state(ds.BACKFILL_MARKER,{"completed":True,"entity":c.source_entity,"attribute":True})
    if kind=="repair":
        await ds.insert(shared,[(NOW-120,40,0),(NOW-60,40,0)])
        await db.async_set_model_state(REPAIR,{"completed":False,"from_ts":NOW-120,"to_ts":NOW-60,"removed":0})
    else:
        await db.async_set_model_state(REPAIR,{"completed":True})
        monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_history_prefill._matching_statistics",
                           AsyncMock(return_value=[Row(NOW-7200,40,39,41)]))
    key=REPAIR if kind=="repair" else PREFILL
    reached=asyncio.Event()
    release=asyncio.Event()
    marking=False
    intercepted=False
    real_save=db.async_set_model_state
    real_commit=aiosqlite.Connection.commit
    async def save(k,value):
        nonlocal marking
        marking=k==key and value.get("completed")
        try:
            return await real_save(k,value)
        finally:
            marking=False
    async def commit(conn):
        nonlocal intercepted
        if marking and not intercepted:
            intercepted=True
            await real_commit(conn)
            reached.set()
            await release.wait()
            return
        await real_commit(conn)
    try:
        with monkeypatch.context() as m:
            m.setattr(db,"async_set_model_state",save)
            m.setattr(aiosqlite.Connection,"commit",commit)
            task=asyncio.create_task((u.repair if kind=="repair" else u.prefill).async_run(NOW))
            await asyncio.wait_for(reached.wait(),timeout=3)
            valid=await ds.fetch(shared,0)
            assert valid
            c._source_resolution={"chosen":"individual"}
            u.forecast_evidence.state={"generation":2}
            release.set()
            assert not await task
        marker=await db.async_get_model_state(key)
        assert not marker["completed"] and marker["reason"]=="source_changed"
        assert marker["binding"]=={"entity":"sensor.althermasensors","attribute":True,"generation":1}
        assert await ds.fetch(shared,0)==valid
    finally:
        release.set()
        await db.async_close()


@pytest.mark.parametrize("kind", ["prefill", "repair"])
async def test_cached_and_saved_completion_are_rechecked_after_source_change(hass, tmp_path, monkeypatch, kind):
    """A completed receipt cannot suppress another selected probe, in RAM or after reload."""
    from custom_components.daikin_cycle_ml.dhw_history_prefill import MARKER as PREFILL
    from custom_components.daikin_cycle_ml.dhw_history_repair import MARKER as REPAIR

    c, db, u = await setup(hass, tmp_path, monkeypatch)
    u.forecast_evidence.state = {"generation": 1}
    key = REPAIR if kind == "repair" else PREFILL
    binding = {"entity": c.source_entity, "attribute": True, "generation": 1}
    receipt = {"completed": True, "hours": 1, "checked_v2": True,
               "from_ts": NOW-120, "to_ts": NOW-60, "binding": binding}
    try:
        await db.async_set_model_state(key, receipt)
        await db.async_set_model_state(REPAIR, receipt)
        await db.async_set_model_state(ds.BACKFILL_MARKER, {"completed": True, "binding": binding})
        reader = u.repair if kind == "repair" else u.prefill
        assert not await reader.async_run(NOW)
        assert reader.retry_at == float("inf") and reader.result == receipt
        # The old source owns the earlier data; the new source's import is not complete.
        c._source_resolution = {"chosen": "individual"}
        u.forecast_evidence.state = {"generation": 2}
        await db.async_set_model_state(ds.BACKFILL_MARKER, {"completed": False, "binding": binding})
        assert not await reader.async_run(NOW+1)
        assert NOW+1 < reader.retry_at < float("inf")
        assert await db.async_get_model_state(key) == receipt
        fresh = du.DhwUsage(hass, c)
        fresh.forecast_evidence.state = {"generation": 2}
        restarted = fresh.repair if kind == "repair" else fresh.prefill
        assert not await restarted.async_run(NOW+2)
        assert NOW+2 < restarted.retry_at < float("inf")
        assert await db.async_get_model_state(key) == receipt
    finally:
        await db.async_close()


@pytest.mark.parametrize("found", [None, ("sensor.a", False)])
async def test_stale_selection_cannot_start_a_completed_marker_commit(tmp_path, found):
    """Missing selection or an already superseded binding persists an incomplete receipt."""
    db = CycleDB(str(tmp_path/"stale-marker.db"), journal_mode="wal")
    await db.async_initialize()
    try:
        receipt = await du.persist_history_marker(
            db, ds.BACKFILL_MARKER, {"completed": True}, (found, 1), lambda: False,
        )
        assert not receipt["completed"] and receipt["reason"] == "source_changed"
        assert await db.async_get_model_state(ds.BACKFILL_MARKER) == receipt
        assert du.history_marker_status(receipt, (found, 1)) is False
    finally:
        await db.async_close()



async def test_live_daily_rollup_with_stale_shared_reader(tmp_path):
    """The active tank-history reader cannot pin an obsolete write snapshot."""
    from datetime import UTC, datetime
    now = 1_790_000_000.0

    db = CycleDB(str(tmp_path / "rollup-wal.db"), journal_mode="wal", report_tz=UTC)
    await db.async_initialize()
    await ds.migrate_v36(db._require())
    try:
        shared = db._require()
        await ds.insert(shared, [(now-120, 40, 4), (now-60, 41, 4)])
        start = now-1800
        day = datetime.fromtimestamp(start, UTC).date().isoformat()
        await db.async_insert_cycle({"start_ts": start, "end_ts": now-600,
                                     "duration_s": 1200, "mode": "heating"})
        async with shared.execute("SELECT ts,temp FROM dhw_tank_samples_visible ORDER BY ts") as reader:
            assert (await reader.fetchone())[1] == 40
            # Another writer commits after the shared cursor's read snapshot.
            await ds.insert_live(db.path, (now,42,4), lambda _: None, [])
            assert await db.async_rollup_day(day) == 1
            assert (await reader.fetchone())[1] == 41
        async with shared.execute("SELECT total_duration_s FROM daily_summary WHERE day=?", (day,)) as cur:
            assert (await cur.fetchone())[0] == 1200
        assert (await ds.fetch(shared, 0))[-1] == (now, 42, 4)
        assert not shared.in_transaction
    finally:
        await db.async_close()


@pytest.mark.parametrize("owner", ["model", "maintenance"])
async def test_live_sample_waits_for_known_independent_writer(tmp_path, monkeypatch, owner):
    """The known in-process writer completes before a live SQL attempt, without spinning."""
    db = CycleDB(str(tmp_path / "admission.db"), journal_mode="wal")
    await db.async_initialize()
    await ds.migrate_v36(db._require())
    reached, release, attempted = asyncio.Event(), asyncio.Event(), asyncio.Event()
    real_execute = aiosqlite.Connection.execute
    real_commit = aiosqlite.Connection.commit
    hold = False
    async def commit(conn):
        nonlocal hold
        if hold and asyncio.current_task() is writer_task:
            hold = False
            reached.set()
            await release.wait()
        await real_commit(conn)
    def execute(conn, sql, *args, **kwargs):
        if sql.startswith("INSERT OR REPLACE INTO dhw_tank_samples"):
            attempted.set()
        return real_execute(conn, sql, *args, **kwargs)
    try:
        monkeypatch.setattr(aiosqlite.Connection, "commit", commit)
        monkeypatch.setattr(aiosqlite.Connection, "execute", execute)
        hold = True
        if owner == "model":
            writer_task = asyncio.create_task(db.async_set_model_state("writer_test", {"done": True}))
        else:
            writer_task = asyncio.create_task(db.async_run_maintenance(vacuum=False))
        await asyncio.wait_for(reached.wait(), 3)
        sample = asyncio.create_task(ds.insert_live(db.path, (NOW,42,4), lambda _: None, []))
        try:
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(attempted.wait(), .25)
        finally:
            release.set()
            await writer_task
            await sample
        assert await ds.fetch(db._require(), 0)==[(NOW,42,4)]
        if owner == "model":
            assert await db.async_get_model_state("writer_test")=={"done": True}
    finally:
        release.set()
        await db.async_close()


async def test_live_writer_admission_cancels_times_out_and_never_blocks_other_database(tmp_path, monkeypatch):
    from custom_components.daikin_cycle_ml.storage import write_admission

    db = CycleDB(str(tmp_path / "admission-one.db"), journal_mode="wal")
    other = CycleDB(str(tmp_path / "admission-two.db"), journal_mode="wal")
    await db.async_initialize()
    await other.async_initialize()
    await ds.migrate_v36(db._require())
    await ds.migrate_v36(other._require())
    gate = write_admission.for_path(db.path)
    try:
        assert gate is write_admission.for_path(db.path)
        assert gate is not write_admission.for_path(other.path)
        async with gate:
            task = asyncio.create_task(ds.insert_live(db.path,(NOW,42,4),lambda _:None,[]))
            await asyncio.sleep(0)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            # A different database remains independently writable.
            await asyncio.wait_for(ds.insert_live(other.path,(NOW,43,4),lambda _:None,[]),1)
            with monkeypatch.context() as m:
                m.setattr(ds,"SAMPLE_WRITE_BUDGET_S",.05)
                with pytest.raises(ds.SampleBusy,match="admission timed out"):
                    await ds.insert_live(db.path,(NOW,44,4),lambda _:None,[])
            assert await ds.fetch(db._require(),0)==[]
        assert not gate.locked()
        await ds.insert_live(db.path,(NOW,45,4),lambda _:None,[])
        assert await ds.fetch(db._require(),0)==[(NOW,45,4)]
        assert await ds.fetch(other._require(),0)==[(NOW,43,4)]
    finally:
        await db.async_close()
        await other.async_close()


async def test_live_writer_budget_never_starts_unaffordable_sql(tmp_path, monkeypatch):
    db = CycleDB(str(tmp_path / "admission-budget.db"), journal_mode="wal")
    await db.async_initialize()
    await ds.migrate_v36(db._require())
    try:
        # After admission, too little of the same five-second budget remains
        # to start a new SQLite attempt. The observation can still be queued.
        monkeypatch.setattr(ds,"SAMPLE_WRITE_BUDGET_S",.05)
        with pytest.raises(ds.SampleBusy,match="write budget exhausted"):
            await ds.insert_live(db.path,(NOW,42,4),lambda _:None,[])
        assert await ds.fetch(db._require(),0)==[]
        assert not ds.write_admission.for_path(db.path).locked()
    finally:
        await db.async_close()


async def test_maintenance_rechecks_primary_ownership_after_writer_admission(tmp_path, monkeypatch):
    from custom_components.daikin_cycle_ml.storage import write_admission

    db = CycleDB(str(tmp_path / "maintenance-admission.db"), journal_mode="wal")
    await db.async_initialize()
    reached = asyncio.Event()
    original = db.async_flush_pending_cop_samples
    async def flush(**kwargs):
        result = await original(**kwargs)
        reached.set()
        return result
    monkeypatch.setattr(db,"async_flush_pending_cop_samples",flush)
    shared = db._require()
    try:
        async with write_admission.for_path(db.path):
            task = asyncio.create_task(db.async_run_maintenance(vacuum=False))
            await asyncio.wait_for(reached.wait(),1)
            # Maintenance passed its first check but the primary now belongs
            # to another caller while the independent writer is queued.
            await shared.execute("INSERT INTO model_state VALUES (?,?,?)",("pending-owner","true",NOW))
            assert shared.in_transaction
        with pytest.raises(sqlite3.OperationalError,match="maintenance deferred"):
            await task
        assert shared.in_transaction
        with sqlite3.connect(db.path) as reader:
            assert reader.execute("SELECT 1 FROM model_state WHERE key='pending-owner'").fetchone() is None
        await shared.rollback()
        assert not shared.in_transaction
        assert (await db.async_run_maintenance(vacuum=False))["cycles_deleted"]==0
    finally:
        await db.async_close()


async def test_publication_receipt_survives_crash_before_backfill_marker(hass, tmp_path, monkeypatch):
    from datetime import UTC
    from custom_components.daikin_cycle_ml.dhw_forecast_evidence import ForecastEvidence
    from custom_components.daikin_cycle_ml.engine.dhw_forecast_evidence import probe_id
    c, db, u = await setup(hass, tmp_path, monkeypatch)
    original_save = db.async_set_model_state

    async def crash_before_marker(key, value):
        if key == ds.BACKFILL_MARKER:
            raise asyncio.CancelledError
        await original_save(key, value)

    try:
        with monkeypatch.context() as m:
            m.setattr(db, "async_set_model_state", crash_before_marker)
            with pytest.raises(asyncio.CancelledError):
                await u._maybe_backfill(NOW)
        prior = await ds.fetch(db._require(), 0)
        assert len(prior) == 2 and all(row[1] == 65 for row in prior)
        assert await db.async_get_model_state(ds.BACKFILL_MARKER) is None
        owner = await db.async_get_model_state(ds.HISTORY_OWNER_KEY)
        assert owner["entity"] == "sensor.althermasensors"
        assert owner["probe"] == probe_id("sensor.althermasensors")
        await db.async_close()
        c._source_resolution = {"chosen": "individual"}
        db2 = CycleDB(db.path, journal_mode="wal")
        await db2.async_initialize()
        c.db = db2
        try:
            u2 = du.DhwUsage(hass, c)
            assert not await u2._maybe_backfill(NOW + 3600)
            assert await ds.fetch(db2._require(), 0) == prior
            assert await db2.async_get_model_state(ds.HISTORY_OWNER_KEY) == owner
            proof = ForecastEvidence()
            second_probe = probe_id(V2)
            assert await proof.record(db2, "b" * 64, NOW + 3600, UTC, probe=second_probe)
            assert proof.state["source_since"] == NOW + 3600
            assert proof.state["training_source"] == second_probe
            # A different probe cannot publish even partially non-overlapping rows.
            assert await ds.insert_history(db2.path, [(NOW + 60, 48, 0)], [], lambda: True,
                                           owner={"entity": V2, "attribute": False, "probe": second_probe}) is None
            assert await ds.fetch(db2._require(), 0) == prior
        finally:
            await db2.async_close()
    finally:
        await db.async_close()


async def test_empty_failed_import_does_not_bind_replacement_probe(hass, tmp_path, monkeypatch):
    c, db, u = await setup(hass, tmp_path, monkeypatch)
    try:
        async def empty(*_):
            return []
        with monkeypatch.context() as m:
            m.setattr(du, "_recorder_points", empty)
            assert not await u._maybe_backfill(NOW)
        marker = await db.async_get_model_state(ds.BACKFILL_MARKER)
        assert not marker["completed"] and marker["reason"] == "no_history"
        assert await db.async_get_model_state(ds.HISTORY_OWNER_KEY) is None
        c._source_resolution = {"chosen": "individual"}
        assert await u._maybe_backfill(NOW + du.BACKFILL_RETRY_S + 1)
        owner = await db.async_get_model_state(ds.HISTORY_OWNER_KEY)
        assert owner["entity"] == V2
        assert all(row[1] == 48 for row in await ds.fetch(db._require(), 0))
    finally:
        await db.async_close()

async def test_failed_empty_replacement_zero_overlap_never_claims_history(hass, tmp_path, monkeypatch):
    c, db, u = await setup(hass, tmp_path, monkeypatch)
    try:
        async def empty(*_):
            return []
        with monkeypatch.context() as m:
            m.setattr(du, "_recorder_points", empty)
            assert not await u._maybe_backfill(NOW)
        marker = await db.async_get_model_state(ds.BACKFILL_MARKER)
        assert not marker["completed"] and "binding" not in marker
        c._source_resolution = {"chosen": "individual"}
        async def bounded(*_):
            return [(NOW-120, 48), (NOW-60, 48), (NOW, None)]
        monkeypatch.setattr(du, "_recorder_points", bounded)
        await ds.insert(db._require(), [(NOW-120, 48, 0), (NOW-60, 48, 0)])
        for tick in (1, 2):
            assert not await u._maybe_backfill(NOW + tick * (du.BACKFILL_RETRY_S + 1))
            marker = await db.async_get_model_state(ds.BACKFILL_MARKER)
            assert not marker["completed"] and marker["reason"] == "history_already_bound"
            assert "binding" not in marker
            assert await db.async_get_model_state(ds.HISTORY_OWNER_KEY) is None
            assert await ds.fetch(db._require(), 0) == [(NOW-120, 48, 0), (NOW-60, 48, 0)]
    finally:
        await db.async_close()


async def test_legacy_completed_import_without_binding_cannot_follow_replacement(hass, tmp_path, monkeypatch):
    from unittest.mock import AsyncMock
    c, db, u = await setup(hass, tmp_path, monkeypatch)
    try:
        marker = {"completed": True, "entity": "sensor.althermasensors", "attribute": True}
        await db.async_set_model_state(ds.BACKFILL_MARKER, marker)
        await ds.insert(db._require(), [(NOW-60, 65, 0)])
        c._source_resolution = {"chosen": "individual"}
        reader = AsyncMock()
        monkeypatch.setattr(du, "_recorder_points", reader)
        assert not await u._maybe_backfill(NOW)
        assert u.backfill["reason"] == "history_already_bound"
        reader.assert_not_awaited()
        assert await db.async_get_model_state(ds.BACKFILL_MARKER) == marker
        assert await ds.fetch(db._require(), 0) == [(NOW-60, 65, 0)]
    finally:
        await db.async_close()


async def test_stale_epoch_zero_insert_preserves_prior_binding(hass, tmp_path, monkeypatch):
    c, db, u = await setup(hass, tmp_path, monkeypatch)
    try:
        prior = {"entity": "sensor.althermasensors", "attribute": True, "generation": 1}
        await db.async_set_model_state(ds.BACKFILL_MARKER, {"completed": False, "binding": prior})
        u.forecast_evidence.state = {"generation": 2}
        await ds.insert(db._require(), [(NOW-120, 65, 0), (NOW-60, 65, 0)])
        assert not await u._maybe_backfill(NOW)
        marker = await db.async_get_model_state(ds.BACKFILL_MARKER)
        assert not marker["completed"] and marker["reason"] == "history_already_bound"
        assert marker["binding"] == prior
        assert await db.async_get_model_state(ds.HISTORY_OWNER_KEY) is None
        assert await ds.fetch(db._require(), 0) == [(NOW-120, 65, 0), (NOW-60, 65, 0)]
    finally:
        await db.async_close()


async def test_nonempty_recorder_without_completed_minute_is_not_a_receipt(hass, tmp_path, monkeypatch):
    from unittest.mock import AsyncMock
    c, db, u = await setup(hass, tmp_path, monkeypatch)
    try:
        monkeypatch.setattr(du, "_recorder_points", AsyncMock(return_value=[(NOW, 65)]))
        assert not await u._maybe_backfill(NOW)
        marker = await db.async_get_model_state(ds.BACKFILL_MARKER)
        assert not marker["completed"] and marker["reason"] == "no_history"
        assert await db.async_get_model_state(ds.HISTORY_OWNER_KEY) is None
        assert await ds.fetch(db._require(), 0) == []
    finally:
        await db.async_close()


@pytest.mark.parametrize("bound", [False, True])
async def test_legacy_receipt_seeds_training_fence_on_new_probe(hass, tmp_path, monkeypatch, bound):
    from datetime import UTC
    from custom_components.daikin_cycle_ml.dhw_forecast_evidence import ForecastEvidence
    from custom_components.daikin_cycle_ml.engine.dhw_forecast_evidence import probe_id
    c, db, u = await setup(hass, tmp_path, monkeypatch)
    try:
        entity = {"entity": "sensor.althermasensors", "attribute": True}
        marker = {"completed": False, "binding": {**entity, "generation": 1}} if bound else {"completed": True, **entity}
        await db.async_set_model_state(ds.BACKFILL_MARKER, marker)
        proof = ForecastEvidence()
        assert await proof.record(db, "b" * 64, NOW, UTC, probe=probe_id(V2))
        assert proof.state["source_since"] == NOW
        assert proof.state["training_source"] == probe_id(V2)
        assert await db.async_get_model_state(ds.HISTORY_OWNER_KEY) is None
    finally:
        await db.async_close()


async def test_legacy_incomplete_attribute_receipt_rejects_repair_and_prefill(hass, tmp_path, monkeypatch):
    from unittest.mock import AsyncMock
    from custom_components.daikin_cycle_ml.dhw_history_repair import MARKER as REPAIR
    c, db, u = await setup(hass, tmp_path, monkeypatch)
    try:
        await db.async_set_model_state(ds.BACKFILL_MARKER, {"completed": True, "entity": "sensor.althermasensors"})
        reader = AsyncMock()
        monkeypatch.setattr(du, "_recorder_points", reader)
        assert not await u.repair.async_run(NOW)
        await db.async_set_model_state(REPAIR, {"completed": True})
        assert not await u.prefill.async_run(NOW)
        assert await u.repair._history("sensor.althermasensors", NOW-120, NOW, None) is None
        assert await u.repair._history("sensor.althermasensors", NOW-120, NOW, (V2, False)) == []
        reader.assert_not_awaited()
        assert await ds.fetch(db._require(), 0) == []
    finally:
        await db.async_close()


async def test_readvise_excludes_samples_before_new_source_epoch(hass, tmp_path, monkeypatch):
    from unittest.mock import AsyncMock, Mock

    c, db, u = await setup(hass, tmp_path, monkeypatch)
    try:
        # Valid temperature samples from two distinct sensor epochs. Schedule
        # advice must not learn from the old sensor even if history is retained.
        await ds.insert(db._require(), [(NOW-180, 65, 0), (NOW-120, 65, 0),
                                        (NOW-60, 48, 0), (NOW, 49, 0), (NOW+60, 50, 0)])
        u.forecast_evidence.state = {"source_since": NOW-60.5}
        u.advice = {"reason": "old_schedule"}
        u._advised_with = None
        advise = AsyncMock(return_value={"reason": "new_schedule"})
        refresh = Mock()
        monkeypatch.setattr(u, "async_advise", advise)
        monkeypatch.setattr(u, "refresh", refresh)
        await u._readvise(NOW)
        advise.assert_awaited_once_with(NOW, [(NOW-60, 48, 0), (NOW, 49, 0)])
        refresh.assert_called_once_with(NOW)
        assert u.advice == {"reason": "new_schedule"}
    finally:
        await db.async_close()
