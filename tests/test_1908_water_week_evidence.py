"""Weekly run advice must not learn from a holiday or held modern samples."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_stock, dhw_week
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank


@pytest.mark.parametrize(
    "kind",
    ["observed", "legacy", "held_gap", "held_start", "held_end", "holiday_middle", "holiday_start"],
)
def test_weekly_run_learning_requires_qualified_evidence(kind: str) -> None:
    base = datetime(2026, 12, 1, tzinfo=UTC).timestamp()
    # Two runs separated by 48 hours, allowing a full intermediate holiday.
    start, stop = base + 3600, base + 49 * 3600
    runs = [
        {"start_ts": base, "end_ts": start, "kwh": 3.0, "compressor_only": True},
        {"start_ts": stop, "end_ts": stop + 3600, "kwh": 3.0, "compressor_only": True},
    ]
    samples = []
    for minute in range(50 * 60 + 1):
        flag = tank.OBSERVED if kind != "legacy" else 0
        if kind == "held_gap" and 8 * 60 <= minute < 12 * 60:
            flag = 0
        elif kind == "held_start" and minute == 0:
            # One valid report before the run makes this a modern held value.
            flag = 0
        elif kind == "held_end" and 56 <= minute <= 60:
            flag = 0
        if (
            (kind == "holiday_middle"
            and 24 * 60 <= minute < 48 * 60)
            or (kind == "holiday_start"
            and minute < 24 * 60)
        ):
            flag |= tank.HOLIDAY
        if minute < 60 or 49 * 60 <= minute < 50 * 60:
            flag |= tank.HEATING
        samples.append((base + 60 * minute, 54.0, flag))
    if kind == "held_start":
        samples.insert(0, (base - 60, 53.0, tank.OBSERVED))
    learned = dhw_week.learn(samples, [], runs, [], dhw_stock.Stock(230, 0.6, 54.0), 0.1, UTC)
    if kind in ("observed", "legacy"):
        assert len(learned["gaps"]) == len(learned["spare"]) == 1
        assert learned["spare"][0]["enough"]
    elif kind == "held_start":
        assert learned["spare"] == []  # the start value itself was not observed
    elif kind == "held_end":
        assert learned["gaps"][0]["end_c"] is None
    else:
        assert learned["gaps"] == learned["spare"] == []
