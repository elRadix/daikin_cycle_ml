"""#651 phase 1: tank series, draw detection, standing loss, backfill, sensor."""
from __future__ import annotations

import sqlite3
import time
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiosqlite
import pytest

from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.const import ATTR_3WAY_VALVE, ATTR_BUH_STEP1, ATTR_DHW_TANK_TEMP
from custom_components.daikin_cycle_ml.engine import dhw_tank as dt
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from homeassistant.core import HomeAssistant, State
from tests.test_574_blueprint_support import _setup
from tools.ingest_db import load

T0 = 1_765_000_000.0 // 86400 * 86400   # a UTC midnight
OLD_DB = Path(__file__).parent / "fixtures" / "db" / "epra12eav3_20261206.sql.gz"


def _q(v: float) -> float:
    """ESPAltherma's 0.5 K steps."""
    return round(v * 2) / 2


def _day(start: float = T0, *, heater_evening: bool = False, temp0: float = 44.0) -> list[tuple[float, float, int]]:
    """A day of a 180 L tank: reheat to 50 °C at 02:00, standing loss of
    0.3 K/h, a 6 K shower at 07:00 whose fall goes on for 8 min after the
    tap closes (R5T mid-height), a 2 K wash-up at 19:00, an evening reheat."""
    out: list[tuple[float, float, int]] = []
    temp = temp0
    for m in range(24 * 60):
        ts = start + m * 60
        h = m / 60
        flags = 0
        if 2.0 <= h < 3.0:                       # reheat 44 -> 50
            temp = min(50.0, temp + 0.1)
            flags = dt.HEATING
        elif 7.0 <= h < 7.3:                     # shower: 6 K in 18 min
            temp -= 6.0 / 18
        elif 19.0 <= h < 19.1:                   # dishes: 2 K in 6 min
            temp -= 2.0 / 6
        elif 21.0 <= h < 21.5:
            temp = min(52.0, temp + 0.6)
            flags = dt.HEATING | (dt.HEATER if heater_evening else 0)
        else:
            temp -= 0.3 / 60
        out.append((ts, _q(temp), flags))
    return out


def test_draws_and_standing_loss_of_a_day() -> None:
    day = _day()
    found = dt.draws(day, 180)
    assert [round(d["k"]) for d in found] == [6, 2]
    shower = found[0]
    assert abs(shower["ts"] - (T0 + 7 * 3600)) <= 900   # 0.5 K steps blur the start
    assert shower["kwh"] == pytest.approx(6 * 180 * dt.KWH_PER_K_L, abs=0.15)
    assert 25 <= shower["litres_40"] <= 45          # about 36 L of 40 °C water
    loss = dt.standing_loss(day, found)
    assert loss is not None and loss["k_per_h"] == pytest.approx(0.3, abs=0.08)
    assert dt.hp_max(day) is None and dt.reheats(day) == 2  # legacy history has no positive heater proof
    assert dt.hp_max(_heater_off_observed(day)) == 52.0


def _heater_off_observed(samples):
    return [(ts, value, flags | dt.OBSERVED | (dt.HEATER_OFF_PROVEN if flags & dt.HEATING and not flags & dt.HEATER else 0))
            for ts, value, flags in samples]


def test_heater_reheat_is_not_the_heat_pump_maximum() -> None:
    assert dt.hp_max(_heater_off_observed(_day(heater_evening=True))) == 49.5   # the night reheat only
    assert dt.hp_max([(T0, 45.0, 0)]) is None


def test_mixing_after_a_reheat_is_no_draw() -> None:
    """The top settles 1.5 K in the first minutes after a reheat."""
    s = [(T0 + i * 60, 50.0, dt.HEATING) for i in range(10)]
    s += [(T0 + (10 + i) * 60, 50.0 - min(1.5, i * 0.25), 0) for i in range(60)]
    assert dt.draws(s, 180) == []


def test_slow_loss_never_reads_as_a_draw_and_gaps_split() -> None:
    s = [(T0 + i * 60, _q(50.0 - i * 0.6 / 60), 0) for i in range(12 * 60)]
    assert dt.draws(s, 180) == []
    gap = [(T0, 50.0, 0), (T0 + 3600, 45.0, 0), (T0 + 3660, 45.0, 0)]
    assert dt.draws(gap, 180) == []                  # a hole, not a fall
    assert dt.standing_loss(gap, []) is None


def test_usage_today_and_week() -> None:
    first = _day(T0 - 86400)
    week = first + _day(T0, temp0=first[-1][1])
    res = dt.usage(week, 200, T0, week_start=T0 - 7 * 86400)
    assert res["draws_today"] == 2 and res["draws_week"] == 4
    assert res["kwh_drawn"] == pytest.approx(8 * 200 * dt.KWH_PER_K_L, abs=0.3)
    assert res["standing_loss_kwh_day"] == pytest.approx(0.3 * 200 * dt.KWH_PER_K_L * 24, abs=0.5)
    assert res["reheats_today"] == 2 and res["tank_c"] == week[-1][1] and res["litres"] == 200
    empty = dt.usage([], 180, T0, week_start=T0)
    assert empty["tank_c"] is None and empty["standing_loss_kwh_day"] is None


async def test_migration_v36_on_an_old_database(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    load(OLD_DB, path).close()
    async with aiosqlite.connect(path) as conn:
        assert await ds.migrate_v36(conn) is True       # the table was missing
        assert await ds.migrate_v36(conn) is False      # idempotent
        assert await ds.insert(conn, []) == 0
        assert await ds.insert(conn, [(T0, 50.0, 1), (T0 + 60, 49.5, 0)]) == 2
        assert await ds.fetch(conn, T0 + 30) == [(T0 + 60, 49.5, 0)]
        st = await ds.stats(conn)
        assert st["rows"] == 2 and st["first_ts"] == int(T0)
        assert await ds.prune(conn, T0 + 30) == 1
        runs = await ds.dhw_runs(conn, 0)
        assert runs and all(a <= b for a, b, _ in runs)   # the prod-1 hot-water runs


def test_sample_of_a_snapshot() -> None:
    snap = SimpleNamespace(state="running", mode="dhw", attrs={ATTR_DHW_TANK_TEMP: 48.5, ATTR_BUH_STEP1: "1"})
    assert du.sample_of(snap) == (48.5, dt.HEATING | dt.HEATER)
    valve = SimpleNamespace(state="idle", mode="heating", attrs={ATTR_DHW_TANK_TEMP: 47, ATTR_3WAY_VALVE: "1"})
    assert du.sample_of(valve) == (47.0, 0)
    valve.attrs[ATTR_BUH_STEP1] = "1"
    assert du.sample_of(valve) == (47.0, dt.HEATING | dt.HEATER)
    assert du.sample_of(SimpleNamespace(attrs={ATTR_DHW_TANK_TEMP: -40.7})) is None   # no tank
    assert du.sample_of(None) is None


def test_litres() -> None:
    c = SimpleNamespace(energy_setup={"lines": {"tank": {"litres": 230}}}, options={})
    assert du.litres_of(c) == 230
    assert du.litres_of(SimpleNamespace(options={"model": "ETVH16S18E9W"})) == 180
    assert du.litres_of(SimpleNamespace(options={"energy_tank": 300})) == 300
    assert du.litres_of(SimpleNamespace()) == dt.DEFAULT_LITRES


def test_resample_holds_values_and_flags_runs() -> None:
    rows = du.resample([(T0 + 30, 50.0), (T0 + 150, 48.0)], [(T0 + 120, T0 + 180, True)], T0, T0 + 240)
    assert rows == [(T0 + 60, 50.0, 0), (T0 + 120, 50.0, dt.HEATING | dt.HEATER),
                    (T0 + 180, 48.0, dt.HEATING | dt.HEATER)]


def _coord(entry: Any) -> Any:
    return entry.runtime_data


async def test_setup_samples_and_sensor(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    c = _coord(entry)
    usage = c.dhw_tank
    assert isinstance(usage, du.DhwUsage)
    assert usage.migrated is True                        # v36 creates the table
    assert usage.backfill is not None                     # tried once
    now = time.time()
    c.data.attrs[ATTR_DHW_TANK_TEMP] = 49.0
    assert await usage.async_sample(now) is True
    assert usage.cache[-1][1] == 49.0 and usage.last_prune == now
    for i, temp in enumerate([47.5, 46.0, 45.0, 44.0, 43.0]):   # a draw
        c.data.attrs[ATTR_DHW_TANK_TEMP] = temp
        await usage.async_sample(now + 60 * (i + 1))
    c.data.attrs[ATTR_DHW_TANK_TEMP] = 43.0
    await usage.async_sample(now + 60 * 40)                     # the lag passed
    assert c.dhw_usage["draws_week"] == 1
    await usage._on_interval()
    st = next(s for s in hass.states.async_all("sensor") if s.entity_id.endswith("dhw_usage"))
    assert "draws" in st.attributes or st.state is not None
    diag = await du.diagnostics(c)
    assert diag is not None and diag["store"]["rows"] >= 7 and "draws" not in diag["summary"]
    c.data.attrs[ATTR_DHW_TANK_TEMP] = -40.7                    # no tank (yet)
    assert await usage.async_sample(now + 60 * 41) is False


async def test_without_a_tank(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    c = _coord(entry)
    c.dhw_present = False
    c.dhw_tank.cache = []
    c.dhw_tank.refresh(time.time())
    assert c.dhw_usage["state"] is None and c.dhw_usage["reason"] == "no_tank"
    assert c.dhw_usage["comfort_plan"]["status"] == "unavailable"
    assert await du.diagnostics(SimpleNamespace()) is None


async def test_a_database_error_is_logged(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
                                          caplog: pytest.LogCaptureFixture) -> None:
    entry = await _setup(hass)
    usage = _coord(entry).dhw_tank

    async def boom(now: float | None = None) -> bool:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(usage, "async_sample", boom)
    await usage._on_interval()
    assert "tank sample not stored" in caplog.text


async def test_setup_failure_and_mocked_database(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
                                                 caplog: pytest.LogCaptureFixture) -> None:
    assert await du.async_setup_dhw_usage(hass, SimpleNamespace(db=None)) is None
    assert await du.async_setup_dhw_usage(hass, SimpleNamespace(db=SimpleNamespace(_conn=object()))) is None

    async def boom(hass: HomeAssistant, coordinator: Any) -> Any:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(du, "async_setup_dhw_usage", boom)
    entry = await _setup(hass)
    assert _coord(entry).dhw_tank is None
    assert "tank measurement not started" in caplog.text


async def test_backfill_from_the_recorder(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = await _setup(hass)
    c = _coord(entry)
    usage = c.dhw_tank
    now = time.time()
    seen: dict[str, Any] = {}

    async def points(hass_: HomeAssistant, entity: str, attr: bool, start: float) -> list[tuple[float, float]]:
        seen.update(entity=entity, attr=attr)
        return [(now - 3600, 50.0), (now - 1800, 44.0)]

    monkeypatch.setattr(du, "_recorder_points", points)
    res = await usage.async_backfill(now)
    assert res["rows"] >= 59 and res["attribute"] is True and seen["entity"] == c.source_entity

    async def nothing(*_a: Any) -> list[tuple[float, float]]:
        return []

    monkeypatch.setattr(du, "_recorder_points", nothing)
    assert (await usage.async_backfill(now))["reason"] == "no_history"
    monkeypatch.setattr(du, "history_entity", lambda h, c: None)
    assert (await usage.async_backfill(now))["reason"] == "no_tank_entity"
    await usage.async_setup()                     # a restart: table, markers and backfill kept
    assert usage.migrated is False


async def test_history_entity_and_recorder_points(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    c = SimpleNamespace(source_entity="sensor.none")
    assert du.history_entity(hass, c) is None
    hass.states.async_set("sensor.daikin_cycle_ml_dhw_tank_temp", "45")     # our own: skipped
    hass.states.async_set("sensor.altherma_dhw_tank_temp_r5t", "45")
    assert du.history_entity(hass, c) == ("sensor.altherma_dhw_tank_temp_r5t", False)
    assert await du._recorder_points(hass, "sensor.x", False, 0.0) == []    # no recorder

    from homeassistant.components.recorder import history
    from homeassistant.helpers import recorder as rec

    def reports(_hass: Any, start: Any, _end: Any, ids: list[str], **kw: Any) -> dict[str, list[Any]]:
        assert kw["significant_changes_only"] is False      # attribute reports, not state changes (#1530)
        if not kw["include_start_time_state"]:
            return {}
        when = start + timedelta(seconds=100)
        return {ids[0]: [State(ids[0], "on", {ATTR_DHW_TANK_TEMP: v}, last_updated=when) for v in (48, -40.7)]}

    def changes(*args: Any) -> dict[str, list[Any]]:
        when = SimpleNamespace(timestamp=lambda: 100.0)
        return {args[3]: [SimpleNamespace(state=v, last_updated=when) for v in ("46.5", "unavailable", "-40")]}

    class Inst:
        async def async_add_executor_job(self, fn: Any, *args: Any) -> Any:
            return fn(*args)

    monkeypatch.setattr(history, "state_changes_during_period", changes)
    monkeypatch.setattr(history, "get_significant_states", reports)
    monkeypatch.setattr(rec, "get_instance", lambda h: Inst())
    hass.config.components.add("recorder")
    since = time.time() - 1.5 * 86400
    assert await du._recorder_points(hass, "sensor.mono", True, since) == [
        (pytest.approx(since + 100), 48.0), (pytest.approx(since + 100), None)]
    assert await du._recorder_points(hass, "sensor.r5t", False, 0.0) == [(100.0, 46.5), (100.0, None), (100.0, None)]


async def test_combined_recorder_history_never_uses_retained_values_on_unavailable_state(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from homeassistant.components.recorder import history
    from homeassistant.helpers import recorder as rec

    start = time.time() - 3 * 3600
    end = start + 600
    entity = "sensor.combined"
    queried = []

    def reports(_hass, first, last, ids, **kwargs):
        queried.append((first.timestamp(), last.timestamp()))
        return {entity: [
            State(entity, state, {ATTR_DHW_TANK_TEMP: temp},
                  last_updated=first + timedelta(seconds=offset))
            for state, temp, offset in [("on", 48, 0), ("unavailable", 60, 60), ("unknown", 55, 120), ("on", 47, 180)]
        ]}

    class Inst:
        async def async_add_executor_job(self, fn, *args):
            return fn(*args)

    monkeypatch.setattr(history, "get_significant_states", reports)
    monkeypatch.setattr(rec, "get_instance", lambda _h: Inst())
    hass.config.components.add("recorder")
    got = await du._recorder_points(hass, entity, True, start, end)
    assert [v for _, v in got] == [48.0, None, None, 47.0]
    assert queried == [(pytest.approx(start), pytest.approx(end))]
