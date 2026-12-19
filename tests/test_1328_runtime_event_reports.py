"""#1328: report calendar dates with independently persisted defrost/BUH."""
from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml.storage import report_builder as builder
from custom_components.daikin_cycle_ml.storage import report_query as query
from custom_components.daikin_cycle_ml.storage import reports as store
from custom_components.daikin_cycle_ml.storage.db import CycleDB

EVENTS = {"defrost_count": 2, "defrost_duration_s": 420, "buh_total_s": 300, "buh_defrost_s": 120}


@pytest.fixture
async def db(tmp_path):
    instance = CycleDB(str(tmp_path / "events.db"))
    await instance.async_open()
    await instance.async_initialize()
    try:
        yield instance
    finally:
        await instance.async_close()


async def _report(db, period, key):
    return await query.get_report(db._require(), period_type=period, key=key, include_days=True)


@pytest.mark.parametrize(("events", "count", "buh"), [
    ({"defrost_count": 2, "defrost_duration_s": 420}, 2, 0),
    ({"buh_total_s": 300}, 0, 5),
])
async def test_runtime_alone_creates_a_report_day(db, events, count, buh):
    day = "2026-11-15"
    await db.async_set_model_state("runtime_acc." + day, events)
    await builder.build_reports(db, today=day)
    day_report = await _report(db, "day", day)
    assert day_report["found"]
    (row,) = day_report["days"]
    assert row["defrost_count"] == count and row["buh_min"] == buh
    assert row["runtime_s"] == 0 and row["cycles"] == 0
    assert row["el_kwh"] is None and row["th_kwh"] is None
    assert day_report["by_mode"] == {}
    month_report = await _report(db, "month", "2026-11")
    assert month_report["data"]["defrost_count"] == count
    assert month_report["data"]["buh_min"] == buh


async def test_repair_archived_month_keeps_existing_totals_and_adds_event_once(db):
    conn = db._require()
    day = "2026-09-10"
    today = "2026-11-20"
    await db.async_set_model_state("energy_acc.2026-11-17", {"heating_el_kwh": 2})
    await builder.build_reports(db, today=today)
    await store.upsert_period(conn, "month", "2026-09", "all", "2026-09-01", "2026-09-30",
                              {"el_kwh": 91.25, "defrost_count": 9}, True)
    duplicate = {"defrost_count": 6, "el_kwh": 3.0}
    await store.upsert_days(conn, [("2026-09-11", "all", duplicate, [], True)])
    await db.async_set_model_state("runtime_acc." + day, EVENTS)
    await db.async_set_model_state("runtime_acc.2026-09-11", EVENTS)
    await db.async_set_model_state("runtime_acc.2026-09-12", {"defrost_count": 0, "buh_total_s": -5})
    await store.upsert_period(conn, "day", "2026-09-13", "all", "2026-09-13", "2026-09-13",
                              {"defrost_count": 3, "el_kwh": 10}, True)
    await db.async_set_model_state("runtime_acc.2026-09-13", EVENTS)
    state = await db.async_get_model_state(builder.REPORTS_STATE_KEY)
    state.pop("missing_runtime_event_days_v1", None)
    await db.async_set_model_state(builder.REPORTS_STATE_KEY, state)

    for _ in range(2):
        await builder.build_reports(db, today=today)
        (saved,) = await store.fetch_days(conn, "2026-09-11", "2026-09-11")
        assert saved["data"] == duplicate
        assert not (await _report(db, "day", "2026-09-12"))["found"]
        index_only = await _report(db, "day", "2026-09-13")
        assert index_only["data"]["defrost_count"] == 3 and index_only["days"] == []
        report = await _report(db, "day", day)
        assert report["found"] and report["data"]["defrost_count"] == 2
        month = await _report(db, "month", "2026-09")
        assert month["data"]["el_kwh"] == 91.25
        assert month["data"]["defrost_count"] == 11
        assert month["data"]["buh_min"] == 5
        assert [d["day"] for d in month["days"]] == [day, "2026-09-11"]


async def test_archive_recovery_is_atomic_when_period_write_fails(db):
    from sqlite3 import IntegrityError

    conn = db._require()
    day = "2026-09-10"
    today = "2026-11-20"
    await db.async_set_model_state("energy_acc.2026-11-17", {"heating_el_kwh": 2})
    await builder.build_reports(db, today=today)
    await db.async_set_model_state("runtime_acc." + day, EVENTS)
    state = await db.async_get_model_state(builder.REPORTS_STATE_KEY)
    state.pop(builder.RUNTIME_EVENTS_REPAIR_KEY)
    await db.async_set_model_state(builder.REPORTS_STATE_KEY, state)
    await conn.execute("""
        CREATE TEMP TRIGGER reject_event_period BEFORE INSERT ON period_reports
        WHEN NEW.period_type='month' AND NEW.period_key='2026-09'
        BEGIN SELECT RAISE(ABORT, 'cannot index archived event'); END
    """)
    with pytest.raises(IntegrityError, match="cannot index archived event"):
        await builder.build_reports(db, today=today)
    assert await store.fetch_days(conn, day, day) == []
    assert not (await _report(db, "day", day))["found"]
    assert not (await db.async_get_model_state(builder.REPORTS_STATE_KEY)).get(builder.RUNTIME_EVENTS_REPAIR_KEY)
    await conn.execute("DROP TRIGGER reject_event_period")
    await builder.build_reports(db, today=today)
    assert (await _report(db, "month", "2026-09"))["data"]["defrost_count"] == 2


async def test_invalid_or_already_accounted_events_do_not_change_archives(db):
    conn = db._require()
    today = "2026-11-20"
    await db.async_set_model_state("energy_acc.2026-11-17", {"heating_el_kwh": 2})
    await builder.build_reports(db, today=today)
    await db.async_set_model_state("runtime_acc.2026-09-10", {"defrost_count": True, "buh_total_s": 10 ** 400})
    await db.async_set_model_state("runtime_acc.2026-09-11", EVENTS)
    await db.async_set_model_state("energy_acc.2026-09-11", {"heating_el_kwh": 10, "heating_th_kwh": 31})
    state = await db.async_get_model_state(builder.REPORTS_STATE_KEY)
    state.pop(builder.RUNTIME_EVENTS_REPAIR_KEY)
    await db.async_set_model_state(builder.REPORTS_STATE_KEY, state)
    await builder.build_reports(db, today=today)
    assert not (await _report(db, "day", "2026-09-10"))["found"]
    # The targeted repair must not freeze a row that omits separate retained energy.
    assert not (await _report(db, "day", "2026-09-11"))["found"]
    assert (await db.async_get_model_state("energy_acc.2026-09-11"))["heating_el_kwh"] == 10
    assert await store.runtime_event_days(conn) == ["2026-09-11"]


@pytest.mark.parametrize("event_changed", [True, False], ids=["source-cleared", "day-already-saved"])
async def test_archive_repair_checks_for_changes_since_candidate_scan(db, monkeypatch, event_changed):
    """Do not fabricate measurements or double-count an independently saved day."""
    conn = db._require()
    day = "2026-09-10"
    await db.async_set_model_state("runtime_acc." + day, EVENTS)
    await store.upsert_period(conn, "month", "2026-09", "all", "2026-09-01", "2026-09-30",
                              {"el_kwh": 91.25, "defrost_count": 9}, True)
    recorded = {"el_kwh": 4.0, "defrost_count": 3}
    fetch = store.fetch_sources

    async def concurrent_change(*args, **kwargs):
        # The candidate has been enumerated, but the repair has not inserted its row.
        if event_changed:
            await db.async_set_model_state("runtime_acc." + day, {})
        else:
            await store.upsert_days(conn, [(day, "all", recorded, [], True)])
        return await fetch(*args, **kwargs)

    monkeypatch.setattr(store, "fetch_sources", concurrent_change)
    added = await builder._recover_runtime_events(
        conn, "2026-11-17", "2026-11-20", "2026-11-19", 9, 60.0, None,
    )
    assert added == set()
    rows = await store.fetch_days(conn, day, day)
    assert [row["data"] for row in rows] == ([] if event_changed else [recorded])
    (month,) = await store.fetch_periods(conn, "month", ["2026-09"], mode="all")
    assert month["data"]["el_kwh"] == 91.25
    assert month["data"]["defrost_count"] == 9
