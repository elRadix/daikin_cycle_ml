"""Equivalent hot-water exclusions and batched hourly rollups (#1954)."""
from __future__ import annotations

import math
import random
import time
from itertools import pairwise

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_tank as tank
from custom_components.daikin_cycle_ml.storage.db import CycleDB


def test_busy_ranges_matches_inclusive_membership_with_adversarial_intervals() -> None:
    rng = random.Random(1954)
    for _ in range(80):
        raw = [(float(rng.randrange(-100, 100)), float(rng.randrange(-100, 100)))
               for _ in range(rng.randrange(50))]
        raw.extend([(200.0, 210.0), (210.0, 220.0), (220.0, 220.0),
                    (math.nan, 0.0), (0.0, math.nan), (math.inf, math.inf)])
        rng.shuffle(raw)
        merged = tank.busy_ranges(raw)
        assert all(b < c for (_, b), (c, _) in pairwise(merged))
        for ts in [*range(-110, 231), -math.inf, math.inf, math.nan]:
            assert tank.in_busy_ranges(merged, ts) == any(a <= ts <= b for a, b in raw)
    assert not tank.in_busy_ranges(tank.busy_ranges([]), 0.0)


async def test_hourly_rollup_bounded_batches_preserve_full_buckets(tmp_path, monkeypatch) -> None:
    db = CycleDB(tmp_path / "rollup.db")
    await db.async_open()
    await db.async_initialize()
    try:
        now = int(time.time() // 3600) * 3600 + 300
        hours = [int(now // 3600) - 1 - i for i in range(260)]
        conn = db._require()
        rows = []
        for hour in hours:
            base = hour * 3600
            # Extra co-fire and classifier artifacts must not enter the rollup.
            rows.extend([(base + 60, 3.0, 30.0, 5.0, 12.0, "heating", 0, 0),
                         (base + 120, 5.0, 32.0, 7.0, 14.0, "heating", 0, 0),
                         (base + 180, 90.0, None, None, None, "heating", 1, 0),
                         (base + 240, 80.0, None, None, None, "heating", 0, 1)])
        await conn.executemany("INSERT INTO cop_samples(ts,cop,lwt,outdoor,flow_lmin,mode,boiler_active,is_transition_artifact) VALUES(?,?,?,?,?,?,?,?)", rows)
        await conn.commit()
        calls: list[int] = []
        original = conn.executemany

        def tracked(sql, seq):
            if "INSERT INTO cop_hourly" in sql:
                calls.append(len(seq))
            return original(sql, seq)

        monkeypatch.setattr(conn, "executemany", tracked)
        assert await db.async_rollup_cop_hourly(window_hours=300) == 260
        assert calls == [128, 128, 4]
        async with conn.execute("SELECT ts_hour,n_samples,cop_mean,cop_p10,cop_p50,cop_p90,cop_std,lwt_mean,outdoor_mean,outdoor_min,outdoor_max,flow_mean FROM cop_hourly ORDER BY ts_hour") as cursor:
            result = [tuple(x) for x in await cursor.fetchall()]
        assert [x[0] for x in result] == sorted(hours)
        for row in result:
            assert row[1:] == pytest.approx((2, 4.0, 3.2, 4.0, 4.8, 1.0, 31.0, 6.0, 5.0, 7.0, 13.0))
        assert await db.async_rollup_cop_hourly(window_hours=300) == 260
        assert calls == [128, 128, 4] * 2
        assert await db.async_integrity_check()
    finally:
        await db.async_close()
