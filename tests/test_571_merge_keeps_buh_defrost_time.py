"""#571 diagnostics: a forward-merged run said "BUH used, 0 min".

The reporter's last cycle (720 s, ``is_reconstructed`` from the forward
merge; its features row still holds the keeper's 479 s) had ``buh_used`` /
``defrost_used`` 1 but ``buh_s`` / ``defrost_s`` 0: ``_apply_merge``
carried the flags of the absorbed run (#400) but not its seconds (#421),
so the card showed 0 min and the proportional penalty had nothing to use.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.storage.db import CycleDB

FIX = Path(__file__).parent / "fixtures/diagnostics/erga08evh7_1_36_1_00d1db6c66_202612011834.json"
LAST = json.loads(FIX.read_text())["store"]["last_cycle"]
T0 = 1796129842.0


def _rec(start, end, **kw):
    return {"start_ts": start, "end_ts": end, "duration_s": int(end - start), "mode": "heating",
            "is_transient": 0, "dT_max": 4.4, "dT_avg": 3.7, "rps_max": 54, "rps_avg": 39, "outdoor_temp": 8.0,
            "buh_used": 0, "defrost_used": 0, "quality_score": 57, "thermal_kw_avg": 3.4, **kw}


def test_report_had_flags_without_seconds():
    assert LAST["duration_s"] == 720 and LAST["is_reconstructed"] == 1
    assert LAST["buh_used"] == 1 and LAST["defrost_used"] == 1
    assert LAST["buh_s"] == 0 and LAST["defrost_s"] == 0


@pytest.mark.asyncio
async def test_merge_sums_buh_and_defrost_seconds(tmp_path):
    db = CycleDB(str(tmp_path / "t.db"))
    await db.async_initialize()
    try:
        # the keeper (479 s, as its features row) and the piece after a short stop
        await db.async_insert_cycle(_rec(T0, T0 + 479, buh_s=0.0, defrost_s=0.0))
        second = await db.async_insert_cycle(_rec(T0 + 509, T0 + 720, buh_used=1, buh_s=200.0,
                                                  defrost_used=1, defrost_s=150.0))
        assert await db.async_merge_cycle_forward(second) == 1
        cur = await db._require().execute(
            "SELECT duration_s, buh_used, buh_s, defrost_used, defrost_s FROM cycles")
        rows = await cur.fetchall()
        await cur.close()
        assert [tuple(r) for r in rows] == [(720, 1, 200.0, 1, 150.0)]
        # both halves timed: the seconds add up; none timed (old rows): stays NULL
        a = await db.async_insert_cycle(_rec(T0 + 4000, T0 + 4600, buh_used=1, buh_s=60.0))
        b = await db.async_insert_cycle(_rec(T0 + 4630, T0 + 5000, buh_used=1, buh_s=90.0))
        assert a and await db.async_merge_cycle_forward(b) == 1
        c = await db.async_insert_cycle(_rec(T0 + 9000, T0 + 9600))
        d = await db.async_insert_cycle(_rec(T0 + 9630, T0 + 9900))
        assert c and await db.async_merge_cycle_forward(d) == 1
        cur = await db._require().execute("SELECT buh_s, defrost_s FROM cycles ORDER BY start_ts")
        rows = [tuple(r) for r in await cur.fetchall()]
        await cur.close()
        assert rows[1:] == [(150.0, None), (None, None)]
    finally:
        await db.async_close()
