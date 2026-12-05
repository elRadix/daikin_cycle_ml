"""#542: day reports (the Reports card's Day period).

A day is a period of its own: key = the date, compared with the previous
day or the same date last year; built with every day, and once for the
days stored before the "day" type existed. Its report carries the hours of
the day from cop_hourly (COP, water and outdoor temperature, running
minutes per hour).
"""
from __future__ import annotations

import re

import pytest

from custom_components.daikin_cycle_ml.engine import period_reports as pr
from custom_components.daikin_cycle_ml.engine import report_compare as rc
from custom_components.daikin_cycle_ml.storage import report_builder as rb
from custom_components.daikin_cycle_ml.storage import report_query as rq
from custom_components.daikin_cycle_ml.storage import reports as store
from tests.test_508_report_services import _day, _db_with_history

# rows are dated relative to today: run at noon, never across midnight
pytestmark = pytest.mark.usefixtures("at_noon")


def test_day_keys():
    assert pr.period_key("day", "2026-11-28") == "2026-11-28"
    assert pr.period_bounds("day", "2026-11-28") == ("2026-11-28", "2026-11-28")
    assert rc.reference_key("day", "2026-03-01", "previous") == "2026-02-28"
    assert rc.reference_key("day", "2026-11-28", "last_year") == "2025-11-28"
    assert rc.last_year_key("day", "2028-02-29") == "2027-02-28"     # leap day: the 28th
    assert "day" in pr.PERIOD_TYPES


async def test_day_reports_are_built_and_backfilled(tmp_path):
    db = await _db_with_history(tmp_path, days=12)
    try:
        conn = db._require()
        days = await rq.available_keys(conn, "day")
        assert days[0] == _day(1) and len(days) == 12           # newest first, every stored day
        # an install that built its reports before the day type: once, all days
        await conn.execute("DELETE FROM period_reports WHERE period_type = 'day'")
        state = await db.async_get_model_state(rb.REPORTS_STATE_KEY)
        await db.async_set_model_state(rb.REPORTS_STATE_KEY, {k: v for k, v in state.items() if k != "day_periods"})
        out = await rb.build_reports(db, today=_day(0))
        assert out["day_periods"] is True
        assert len(await rq.available_keys(conn, "day")) == 12
        # the next build does not redo them
        await conn.execute("DELETE FROM period_reports WHERE period_type = 'day' AND period_key = ?", (_day(10),))
        await rb.build_reports(db, today=_day(0))
        assert _day(10) not in await rq.available_keys(conn, "day")
        # the report of a day: the same figures as its day row, against the day before
        rep = await rq.get_report(conn, period_type="day", key=_day(3), include_days=True)
        assert rep["found"] and rep["first_day"] == rep["last_day"] == _day(3)
        assert rep["data"]["el_kwh"] == pytest.approx(10.0) and rep["reference"]["key"] == _day(4)
        assert rep["compare"]["metrics"]["cop"]["ref"] is not None
        assert [d["day"] for d in rep["days"]] == [_day(3)] and rep["hours"] == []
    finally:
        await db.async_close()


async def test_hours_of_a_day(tmp_path):
    db = await _db_with_history(tmp_path, days=3)
    try:
        conn = db._require()
        day = _day(2)
        t0 = int(store.day_start_ts(day))
        rows = [
            # 06:00 heating 12 samples (60 min), 06:00 hot water 4 samples, 14:00 heating 6 samples
            ((t0 + 6 * 3600) // 3600, "heating", 12, 4.0, 33.0, 2.0, 1.0, 3.0, 14.0),
            ((t0 + 6 * 3600) // 3600, "dhw", 4, 2.0, 50.0, 2.0, 1.0, 3.0, 16.0),
            ((t0 + 14 * 3600) // 3600, "heating", 6, 5.0, 31.0, 6.0, 5.5, 6.5, 13.0),
            ((t0 - 3600) // 3600, "heating", 12, 9.9, 30.0, 0.0, 0.0, 0.0, 10.0),            # the evening before
            ((t0 + 20 * 3600) // 3600, "heating", 3, None, 30.0, 4.0, 3.5, 4.5, None),      # an hour without a COP
        ]
        await conn.executemany(
            "INSERT INTO cop_hourly (ts_hour, mode, n_samples, cop_mean, lwt_mean, outdoor_mean, outdoor_min, "
            "outdoor_max, flow_mean, updated_ts) VALUES (?,?,?,?,?,?,?,?,?,0)", rows)
        await conn.commit()
        hours = await rq.day_hours(conn, day)
        assert [h["hour"] for h in hours] == [6, 14, 20]
        assert hours[2]["cop_mean"] is None and hours[2]["flow_mean"] is None and hours[2]["lwt_mean"] == 30.0
        h6 = hours[0]
        assert h6["modes"] == ["dhw", "heating"] and h6["samples"] == 16 and h6["run_min"] == 60.0
        assert h6["cop_mean"] == pytest.approx((4.0 * 12 + 2.0 * 4) / 16, abs=0.01)   # weighted by samples
        assert hours[1]["run_min"] == 30.0 and hours[1]["cop_mean"] == 5.0
        heat = await rq.day_hours(conn, day, "heating")
        assert heat[0]["cop_mean"] == 4.0 and heat[0]["samples"] == 12
        rep = await rq.get_report(conn, period_type="day", key=day, include_days=True)
        assert [h["hour"] for h in rep["hours"]] == [6, 14, 20]
        await conn.execute("DROP TABLE cop_hourly")
        assert await rq.day_hours(conn, day) == []                     # no table: no hours
    finally:
        await db.async_close()


async def test_hours_of_a_day_from_the_rollup(tmp_path):
    """#570: cop_hourly as production writes it (ts_hour = epoch hours, rolled
    up from cop_samples). The query compared it with seconds and the day
    report never had an hour."""
    db = await _db_with_history(tmp_path, days=3)
    try:
        conn = db._require()
        day = _day(2)
        t0 = int(store.day_start_ts(day))
        for i in range(12):                                            # 07:00-08:00, every 5 min
            await db.async_insert_cop_sample({"ts": t0 + 7 * 3600 + i * 300, "cop": 4.2, "lwt": 32.0,
                                              "outdoor": 3.0, "flow_lmin": 14.0, "mode": "heating"})
        assert await db._rebuild_cop_hourly_for_hours([(t0 + 7 * 3600) // 3600]) >= 1
        hours = await rq.day_hours(conn, day, sample_interval_s=300.0)
        assert [h["hour"] for h in hours] == [7]
        assert hours[0]["samples"] == 12 and hours[0]["run_min"] == 60.0 and hours[0]["cop_mean"] == 4.2
    finally:
        await db.async_close()


# --- the Reports card ----------------------------------------------------------

def _day_report(tmp_path) -> dict:
    """get_report of one day with its hours, from a real database."""
    import asyncio
    import json

    async def build():
        db = await _db_with_history(tmp_path, days=4)
        try:
            conn = db._require()
            day = _day(2)
            t0 = int(store.day_start_ts(day))
            await conn.executemany(
                "INSERT INTO cop_hourly (ts_hour, mode, n_samples, cop_mean, lwt_mean, outdoor_mean, outdoor_min, "
                "outdoor_max, flow_mean, updated_ts) VALUES (?,?,?,?,?,?,?,?,?,0)",
                [((t0 + h * 3600) // 3600, "heating", 6 + h % 6, 3.5 + h * 0.05, 32.0 - h * 0.1, 1.0 + h * 0.3, h * 0.3, 2.0 + h * 0.3, 14.0)
                 for h in range(0, 24, 2)])
            await conn.commit()
            return json.loads(json.dumps(await rq.get_report(conn, period_type="day", key=day, include_days=True)))
        finally:
            await db.async_close()
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(build())
    finally:
        loop.close()


def test_reports_card_day_and_why(tmp_path):
    import shutil
    if not shutil.which("node"):
        pytest.skip("node not installed")
    from tests.test_508_reports_card import _card_case, _run, _text
    rep = _day_report(tmp_path)
    assert rep["found"] and len(rep["hours"]) == 12
    summary = {"cop": 3.5, "period": "2026-10"}
    cases = {"day_" + lang: {**_card_case(lang, summary), "resp": rep, "ui": {"type": "day"}} for lang in ("en", "nl", "fr")}
    out = _run(cases)
    for lang, word in (("en", "Day"), ("nl", "Dag"), ("fr", "Jour")):
        c = out["cases"]["day_" + lang]
        mdl = c["model"]
        assert mdl["request"]["period_type"] == "day" and mdl["overall"] in ("good", "watch", "act")
        # the label is the date (weekday, day, month, year), not the ISO key
        assert rep["key"] not in mdl["label"] and rep["key"][:4] in mdl["label"]
        assert 'value="day" selected' in c["overview"] and f">{word}</option>" in c["overview"]
        # the badge is explained under the header, and opens the verdicts
        why = re.search(r'<button type="button" class="why (\w+)" data-tab="overview">(.*?)</button>', c["overview"], re.S)
        assert why and why.group(1) == mdl["overall"]
        assert 'class="badge" data-tab="overview"' in c["overview"]
        # hours: running minutes + COP per hour, temperatures per hour
        assert c["energy"].count("<rect") >= 12 and "00h" in c["energy"]
        assert "<path" in c["temps"] and "00h" in c["temps"]
        for tab in ("overview", "energy", "temps", "cycling", "events", "compare"):
            assert not re.search(r"undefined|NaN|\{\w+\}", _text(c[tab])), (lang, tab)
    en = _text(out["cases"]["day_en"]["overview"])
    assert re.search(r"(All \d+ checks are good|Worth a look|Needs action) compared with", en)
