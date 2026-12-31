"""#1530: lost import days, two showers read as one, and draw sizes."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from homeassistant.core import State

from custom_components.daikin_cycle_ml import dhw_history_repair as hr
from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.engine import dhw_balance as balance
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from tests.test_508_period_reports_coordinator import _mk_db

FIXTURE = Path(__file__).parent / "fixtures" / "dhw_1530_two_showers.json"
T0 = dt.datetime(2026, 12, 8, tzinfo=dt.UTC).timestamp()
H = 3600


def _evening() -> list[tank.Sample]:
    points = [(m * 60.0, v) for m, v in json.loads(FIXTURE.read_text())["points"]]
    out = []
    for m in range(182):
        out.append((m * 60.0, next(v for t, v in reversed(points) if t <= m * 60), 0))
    return out


def test_two_real_showers_are_two_draws() -> None:
    found = tank.draws(_evening(), 230)
    assert len(found) == 2
    first, second = found
    assert 55 <= first["onset_ts"] / 60 <= 71 and first["end_ts"] / 60 <= 72       # about 21:00
    assert 88 <= second["onset_ts"] / 60 <= 96 and second["k"] > 29                # about 21:33
    assert first["k"] + second["k"] == pytest.approx(32.1, abs=0.5)


def test_a_coarse_sensor_keeps_one_draw() -> None:
    temps = [50.0] * 5 + [49.5] * 12 + [49.0] * 12 + [48.5] * 30
    assert len(tank.draws([(i * 60.0, v, 0) for i, v in enumerate(temps)], 180)) == 1


def _period(end_c: float = 52.0) -> list[tank.Sample]:
    """Reheat until 01:00, a draw at 06:00, reheat 10:00 to 11:00."""
    out: list[tank.Sample] = []
    for m in range(12 * 60):
        heating = m <= 60 or 600 <= m <= 660
        temp = 52.0 if m < 360 else 50.0 if m < 600 else end_c
        out.append((T0 + m * 60, temp, tank.HEATING if heating else 0))
    return out


def _runs(**second: Any) -> list[dict[str, Any]]:
    return [{"end_ts": T0 + H, "kwh": 6.0, "compressor_only": True},
            {"end_ts": T0 + 11 * H, "kwh": 2.0, "compressor_only": True, **second}]


def test_the_next_reheat_sizes_the_draw() -> None:
    samples = _period()
    raw = tank.draws(samples, 230)
    assert len(raw) == 1 and raw[0]["kwh"] == 0.53
    got = balance.reconcile(raw, samples, _runs(), 230, 1.2)
    assert got[0]["kwh"] == pytest.approx(1.5) and got[0]["measured"] is True       # 2.0 in - 0.5 lost
    assert got[0]["litres_40"] == round(tank.litres_40(1.5))
    assert raw[0]["kwh"] == 0.53                                                   # input untouched
    warmer = balance.reconcile(raw, _period(53.0), _runs(), 230, 1.2)
    assert warmer[0]["kwh"] == pytest.approx(1.5 - tank.kwh(1, 230), abs=0.01)     # stored, not drawn


@pytest.mark.parametrize(("second", "loss"), [
    ({}, None), ({"kwh": None}, 1.2), ({"compressor_only": False}, 1.2), ({"kwh": 40.0}, 1.2), ({"kwh": 0.5}, 1.2),
])
def test_an_incomplete_balance_keeps_the_sensor_size(second: dict[str, Any], loss: float | None) -> None:
    samples = _period()
    raw = tank.draws(samples, 230)
    assert balance.reconcile(raw, samples, _runs(**second), 230, loss) == raw


def test_a_gap_or_unknown_end_temperature_is_no_balance() -> None:
    samples = _period()
    raw = tank.draws(samples, 230)
    holed = [s for s in samples if not T0 + 7 * H < s[0] < T0 + 8 * H]
    assert balance.reconcile(raw, holed, _runs(), 230, 1.2) == raw
    assert balance.reconcile(raw, [], _runs(), 230, 1.2) == raw


class _Reports:
    """The recorder of a combined sensor: one state, a tank report a minute."""

    def __init__(self, first: float, last: float) -> None:
        self.first, self.last = first, last

    @staticmethod
    def temp(ts: float) -> float:
        """Every day a draw at 07:00 and a reheat at 11:00."""
        hour = (ts - T0) % 86400 / H
        return 40.0 if 7 <= hour < 11 else 52.0

    def __call__(self, _hass: Any, start: Any, end: Any, ids: list[str], **_kw: Any) -> dict[str, list[State]]:
        a, b = max(start.timestamp(), self.first), min(end.timestamp(), self.last)
        return {ids[0]: [State(ids[0], "running", {"DHW tank temp. (R5T)": self.temp(ts)},
                               last_updated=dt.datetime.fromtimestamp(ts, dt.UTC))
                         for ts in range(int(a) // 60 * 60, int(b), 60)]}


@pytest.fixture
async def usage(hass: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    from homeassistant.components.recorder import history
    from homeassistant.helpers import recorder as rec

    class Inst:
        async def async_add_executor_job(self, fn: Any, *args: Any) -> Any:
            return fn(*args)

    await hass.config.async_set_time_zone("UTC")
    hass.config.components.add("recorder")
    monkeypatch.setattr(rec, "get_instance", lambda _h: Inst())
    monkeypatch.setattr(history, "get_significant_states", _Reports(T0 + 86400, T0 + 5 * 86400))
    monkeypatch.setattr(du, "history_entity", lambda *_: ("sensor.mono", True))
    db = await _mk_db(tmp_path)
    await ds.migrate_v36(db._require())
    yield du.DhwUsage(hass, SimpleNamespace(db=db, options={"energy_tank": 230}))
    await db.async_close()


async def _broken(usage: Any) -> None:
    """Four imported days at one temperature, then live rows, the last observed."""
    db = usage.coordinator.db
    rows = [(T0 + m * 60, 46.6, 0) for m in range(4 * 1440)]
    rows += [(T0 + 4 * 86400 + m * 60, 52.0, tank.HOLIDAY if m < 5 else 0) for m in range(60)]
    rows += [(T0 + 4 * 86400 + 3600, 51.7, tank.OBSERVED)]
    await ds.insert(db._require(), rows)
    await db.async_set_model_state(ds.BACKFILL_MARKER, {"completed": True, "entity": "sensor.mono", "attribute": True})


async def test_stretched_days_are_read_again(usage: Any) -> None:
    await _broken(usage)
    conn = usage._conn()
    assert await usage.repair.async_run(T0 + 5 * 86400) is True
    rows = await ds.fetch(conn, 0)
    assert rows[0][0] == T0 + 86400                            # before the recorder: removed, not guessed
    assert {r[1] for r in rows} == {40.0, 52.0, 51.7}
    found = tank.draws(rows, 230)
    assert [int((d["onset_ts"] - T0) // 86400) for d in found] == [1, 2, 3]
    by_ts = {r[0]: r for r in rows}
    assert by_ts[T0 + 2 * 86400][2] & tank.OBSERVED            # a real report on a day with a draw
    assert by_ts[T0 + 4 * 86400][2] == tank.HOLIDAY            # own flags kept, no draw: not proven
    assert by_ts[T0 + 4 * 86400 + 3600] == (T0 + 4 * 86400 + 3600, 51.7, tank.OBSERVED)
    assert usage.repair.result["completed"] and usage.repair.result["removed"] == 4 * 1440
    assert await usage.repair.async_run(T0 + 9 * 86400) is False
    again = hr.HistoryRepair(usage)                            # after a restart
    assert await again.async_run(T0 + 9 * 86400) is False and again.result["completed"]


async def test_history_that_is_not_ready_is_asked_again(usage: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    await _broken(usage)
    now = T0 + 5 * 86400
    with monkeypatch.context() as m:
        m.setattr(du, "history_entity", lambda *_: None)
        assert not await usage.repair.async_run(now)           # defer until the original source is proven
        assert await usage.repair.async_run(now + 60) is False

    async def nothing(*_a: Any) -> list[Any]:
        return []

    with monkeypatch.context() as m:
        m.setattr(du, "_recorder_points", nothing)
        await usage.repair.async_run(now + hr.RETRY_S)
        assert not usage.repair.result["completed"]
    assert await usage.repair.async_run(now + 2 * hr.RETRY_S) is True
    assert (await ds.fetch(usage._conn(), 0))[0][0] == T0 + 86400


@pytest.mark.parametrize("live", [None, ("sensor.other_r5t", False)])
async def test_an_unavailable_source_at_startup_is_still_the_imported_one(
    usage: Any, monkeypatch: pytest.MonkeyPatch, live: Any,
) -> None:
    """Live install: the ESPAltherma sensor was not up yet when the repair ran."""
    await _broken(usage)
    usage.coordinator.source_entity = "sensor.mono"
    monkeypatch.setattr(du, "history_entity", lambda *_: live)
    assert await usage.repair.async_run(T0 + 5 * 86400) is True
    assert usage.repair.result["completed"] and usage.repair.result["restored"] > 4000


async def test_setup_does_not_wait_for_the_repair(usage: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    await _broken(usage)
    monkeypatch.setattr(usage, "async_learn", AsyncMock())
    monkeypatch.setattr(usage, "refresh", lambda _now: None)
    await usage.async_setup()
    assert usage.repair.result is None


async def test_another_sensor_or_a_new_install_restores_nothing(usage: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    assert await usage.repair.async_run(T0) is False
    assert usage.repair.result == {"completed": True, "restored": 0, "removed": 0}
    await usage.coordinator.db.async_set_model_state(hr.MARKER, {})
    await _broken(usage)
    monkeypatch.setattr(du, "history_entity", lambda *_: ("sensor.other", False))
    other = hr.HistoryRepair(usage)
    before = await ds.fetch(usage._conn(), 0)
    assert not await other.async_run(T0 + 5 * 86400)
    assert await ds.fetch(usage._conn(), 0) == before           # preserve old source evidence


async def test_learning_uses_the_measured_size(usage: Any) -> None:
    samples = _period()
    conn = usage._conn()
    raw = await usage._measured_draws(samples)
    assert "measured" not in raw[0]
    for start, end, kwh in ((T0, T0 + H, 6.0), (T0 + 10 * H, T0 + 11 * H, 2.0)):
        await conn.execute(
            "INSERT INTO cycles (start_ts, end_ts, duration_s, mode, thermal_kw_avg, buh_used, is_transient) "
            "VALUES (?, ?, ?, 'dhw', ?, 0, 1)", (start, end, end - start, kwh))
    got = await usage._measured_draws(samples)
    assert got[0]["measured"] is True and got[0]["kwh"] > 1.4
    usage.coordinator.options = {}
    assert "measured" not in (await usage._measured_draws(samples))[0]


@pytest.mark.parametrize("interrupt", ["observed", "gap"])
async def test_history_repair_never_joins_equal_unobserved_runs_over_interruptions(tmp_path, interrupt):
    db = await _mk_db(tmp_path)
    try:
        conn = db._require()
        await ds.migrate_v36(conn)
        # Each unobserved constant-temperature stretch is only six hours.
        first = [(T0 + i * 60, 49.0, 0) for i in range(361)]
        second_start = T0 + (362 * 60 if interrupt == "observed" else 24 * H)
        last = [(second_start + i * 60, 49.0, 0) for i in range(361)]
        anchor = [(T0 + 361 * 60, 48.0, tank.OBSERVED)] if interrupt == "observed" else []
        original = first + anchor + last
        await ds.insert(conn, original)
        assert await ds.drop_frozen(conn, hr.FROZEN_S) == 0
        assert await ds.fetch(conn, T0) == original
    finally:
        await db.async_close()
