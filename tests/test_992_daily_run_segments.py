"""Daily Summary labels match persisted calendar-day segments (#992)."""
from __future__ import annotations

import datetime as dt
import shutil
import time
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.coordinator import _compute_daily_summary_recent
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_daily_summary_native_card import _fixture, _run, _text

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")

LABELS = {
    "en": ("Avg run segment", "Longest run segment"),
    "nl": ("Gem. runsegment", "Langste runsegment"),
    "fr": ("Segment moyen", "Plus long segment"),
    "it": ("Segmento medio", "Segmento più lungo"),
}


@pytest.mark.asyncio
async def test_calendar_segments_use_truthful_labels_without_losing_runtime_or_quality(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def local(day: int, hour: int = 0, minute: int = 0) -> float:
        d = dt.datetime(2026, 11, day, hour, minute)
        return time.mktime(d.timetuple())

    start, end = local(10, 9), local(13, 18, 54)
    open_start = end + 30
    now = open_start + 12 * 3600
    monkeypatch.setattr(time, "time", lambda: now)
    db = CycleDB(tmp_path / "synthetic.sqlite")
    await db.async_open()
    try:
        await db.async_initialize()
        conn = db._require()
        await conn.execute(
            "INSERT INTO cycles (start_ts, end_ts, duration_s, mode, is_transient, quality_score)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (start, end, int(end - start), "heating", 0, 100),
        )
        await conn.commit()
        for day in range(10, 15):
            await db.async_rollup_day(f"2026-11-{day}", open_cycle={"start_ts": open_start, "mode": "heating"})
        summary = _compute_daily_summary_recent(await db.async_daily_summary(days=7))
    finally:
        await db.async_close()

    days = sorted(summary["days"], key=lambda d: d["day"])
    assert [d["dur_min"] for d in days] == [900.0, 1440.0, 1440.0, 1439.5, 414.5]
    assert [d["quality_run"] for d in days] == [None, 100, 100, 100, None]
    cases = {}
    for lang in LABELS:
        case = _fixture(lang)
        case["now"] = dt.datetime.fromtimestamp(now, dt.UTC).isoformat()
        state = next(v for v in case["states"].values() if "totals_by_mode" in v.get("attributes", {}))
        state["attributes"].update(summary)
        cases[lang] = {**case, "ui": {"day": "2026-11-12"}}
    out = _run(cases)["cases"]
    for lang, (avg, longest) in LABELS.items():
        stats, html = out[lang]["stats"], out[lang]["html"]
        assert stats["minutes"] == 5634 and stats["runs"] == 6 and stats["longest"] == 1440
        assert stats["quality"] == 100 and stats["cycles"] == stats["good"] == 1
        assert f"{avg} 15 h 39" in _text(html["duration"])
        assert f"{longest} 24 h" in _text(html["duration"])
        assert f"{avg} 15 h 39" in _text(html["overview"])
        assert f"{avg} 15 h 39" in _text(html["cycles"])
        assert longest in _text(html["quality"])  # opened day detail


@pytest.mark.parametrize(("seconds", "shown"), [(3569, "59 min"), (3599, "1 h"), (7199, "2 h"), (43200, "12 h")])
def test_today_run_duration_rounds_into_the_next_hour(seconds: int, shown: str) -> None:
    case = _fixture("en")
    now = dt.datetime.fromisoformat(case["now"]).timestamp()
    current = case["states"]["sensor.daikin_cycle_ml_current_cycle"]
    current.update(state="heating", attributes={"started_at": now - seconds})
    rendered = _text(_run({"one": case})["cases"]["one"]["html"]["today"])
    assert f"running for {shown} ·" in rendered
