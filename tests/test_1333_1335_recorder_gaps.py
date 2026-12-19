"""Reproduce actual HA Recorder gaps without treating missing values as zero."""
import datetime as dt
import threading
from collections.abc import Iterator
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from custom_components.daikin_cycle_ml import control_ledger, energy_statistics, price_cost_tracker
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from homeassistant.components.recorder.db_schema import (
    Base,
    States,
    StatesMeta,
    Statistics,
    StatisticsMeta,
)
from homeassistant.components.recorder.table_managers.states_meta import StatesMetaManager
from homeassistant.components.recorder.table_managers.statistics_meta import StatisticsMetaManager
from homeassistant.core import HomeAssistant
from homeassistant.helpers.recorder import DATA_INSTANCE

_DAY = "2025-10-26"
_TZ = ZoneInfo("Europe/Brussels")
_TS = dt.datetime.fromisoformat(_DAY).replace(tzinfo=_TZ).timestamp()
_HOUR = 3600


@pytest.fixture
def recorder_history(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker]:
    """Run the actual Recorder statistics/history SQL against controlled SQLite rows."""
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(engine)

    async def job(fn):
        return fn()

    recorder = SimpleNamespace(
        thread_id=threading.get_ident(), schema_version=99, max_bind_vars=1000,
        get_session=session, dialect_name="sqlite", async_add_executor_job=job,
        database_engine=SimpleNamespace(optimizer=SimpleNamespace(slow_dependent_subquery=False)),
        states_manager=SimpleNamespace(oldest_ts=_TS - 3 * _HOUR),
    )
    recorder.statistics_meta_manager = StatisticsMetaManager(recorder)
    recorder.states_meta_manager = StatesMetaManager(recorder)
    monkeypatch.setitem(hass.data, DATA_INSTANCE, recorder)
    hass.config.components.add("recorder")
    try:
        yield session
    finally:
        hass.config.components.remove("recorder")
        engine.dispose()


@pytest.mark.parametrize(("case", "expected"), [("same", 1), ("adjacent", 2), ("zero", 0), ("dark", 1)])
async def test_green_total_defers_and_recovers_after_hp_statistic_backfill(hass, recorder_history, case, expected):
    session = recorder_history
    with session.begin() as store:
        for i, sensor in enumerate(("sensor.hp", "sensor.pv", "sensor.export"), 1):
            store.add(StatisticsMeta(id=i, statistic_id=sensor, has_sum=True, unit_of_measurement="kWh",
                                     unit_class="energy", source="recorder"))
            for k in (-1, 0, 1, 2, 3, 4):
                if i == 1 and k == 2 and case != "zero":
                    continue
                if i == 1:
                    value = 4 if case == "zero" and k == 2 else 2 * (k + 1)
                elif i == 2:
                    value = (3 if case == "adjacent" else 1) if k >= {"adjacent": 3, "dark": 4}.get(case, 2) else 0
                else:
                    value = 0
                store.add(Statistics(metadata_id=i, start_ts=_TS + k * _HOUR, sum=value, state=value))
    db = CycleDB(":memory:")
    await db.async_open()
    await db.async_initialize()

    async def refresh():
        coordinator = SimpleNamespace(db=db, energy_setup={"lines": {
            "heat_pump_meter": {"entity": "sensor.hp"}, "solar": {"entities": ["sensor.pv"]},
            "grid": {"exports": ["sensor.export"]}, "import_price": {"number": .25},
        }})
        return await energy_statistics.async_update(
            hass, coordinator, final=[_DAY], by_day={_DAY: {"all": {"data": {"el_kwh": 10}}}}, blocks={}, tz=_TZ,
        )

    try:
        before = await refresh()
        pending = case in ("same", "adjacent")
        assert before.get("green_retry") == ([_DAY] if pending else None)
        assert before["days_green_kwh"] == (0 if pending else 1)
        if case != "zero":
            with session.begin() as store:
                store.add(Statistics(metadata_id=1, start_ts=_TS + 2 * _HOUR, sum=6, state=6))
        after = await refresh()
        assert after["green_kwh"] == expected
        assert after["heat_cost"] == before["heat_cost"] == 2.50
        assert after["days_green_kwh"] == 1 and not after.get("green_retry")
        assert after == await refresh()
    finally:
        await db.async_close()


async def test_savings_and_hourly_cost_do_not_reuse_invalid_tariff(hass, recorder_history):
    session = recorder_history
    with session.begin() as store:
        series = {
            "gap": [(-1, "0.20"), (5, "unavailable"), (8, "0.35"), (20, "0.20")],
            "outside": [(-2, "unknown"), (-1, "0"), (12, "-0.1"), (25, "unavailable")],
            "no_open": [(5, "0.35")],
            "nonfinite": [(-1, "0.20"), (3, "nan"), (6, "0.22")],
        }
        for i, (name, values) in enumerate(series.items(), 1):
            store.add(StatesMeta(metadata_id=i, entity_id="sensor." + name))
            for hour, val in values:
                store.add(States(metadata_id=i, last_updated_ts=_TS + hour * _HOUR, state=val))

    def src(name):
        return {"kind": "entity", "entity": "sensor." + name}

    async def price(name):
        return (await control_ledger.day_prices(hass, src(name), [_DAY], _TZ))[_DAY]

    for name in ("gap", "no_open", "nonfinite"):
        assert await price(name) is None
    assert await price("outside") == pytest.approx(-.052)
    zero, negative = _TS, _TS + 12 * _HOUR
    assert await price_cost_tracker._hour_prices(hass, src("outside"), _TS, (zero, negative)) == {
        zero: 0, negative: -.1,
    }
    middle_gap = _TS + 6 * _HOUR
    assert (await price_cost_tracker._hour_prices(hass, src("gap"), _TS, [middle_gap]))[middle_gap] is None
    with session.begin() as store:
        store.query(States).filter(States.metadata_id == 1, States.state == "unavailable").update({"state": "0.20"})
    assert await price("gap") == pytest.approx(.272)
