"""Run the late tariff evidence path through an actual HA Recorder history query."""
from __future__ import annotations

import datetime as dt
import json
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from homeassistant.components.recorder.db_schema import Base, StateAttributes, States, StatesMeta
from homeassistant.helpers.recorder import DATA_INSTANCE
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from custom_components.daikin_cycle_ml import energy_statistics as es

ENTITY = "sensor.price"


class _HistoryHass:
    """Hold only the coordinator fields consumed by Recorder's real API."""


def _quotes(lo, hi):
    return [
        {"start": dt.datetime.fromtimestamp(start, dt.UTC).isoformat(),
         "end": dt.datetime.fromtimestamp(start + 3600, dt.UTC).isoformat(),
         "value": .3}
        for start in range(int(lo), int(hi), 3600)
    ]


async def _read(scopes, rows):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            meta = StatesMeta(entity_id=ENTITY)
            session.add(meta)
            session.flush()
            for at, quotes in rows:
                attrs = StateAttributes(shared_attrs=json.dumps({
                    "unit_of_measurement": "EUR/kWh", "raw_tomorrow": quotes,
                }))
                session.add(attrs)
                session.flush()
                session.add(States(
                    state=".3", last_updated_ts=at, metadata_id=meta.metadata_id,
                    attributes_id=attrs.attributes_id,
                ))
            session.commit()

        async def run(job):
            return job()

        instance = SimpleNamespace(
            states_meta_manager=SimpleNamespace(get_many=lambda *_: {ENTITY: 1}),
            states_manager=SimpleNamespace(oldest_ts=min(at for at, _ in rows) - 60),
            database_engine=SimpleNamespace(optimizer=SimpleNamespace(slow_dependent_subquery=False)),
            get_session=lambda: Session(engine),
            async_add_executor_job=run,
        )
        hass = _HistoryHass()
        hass.config = SimpleNamespace(components={"recorder"})
        hass.data = {DATA_INSTANCE: instance}
        return await es._verified_retry_prices(hass, {"entity": ENTITY}, scopes)
    finally:
        engine.dispose()


def _scope(lo, hi):
    return {"bounds": [lo, hi], "unit": "EUR/kWh", "platform": "nordpool"}


@pytest.mark.parametrize(("day", "zone", "hours"), [
    ("2026-01-01", "UTC", 24),
    ("2026-03-29", "Europe/Brussels", 23),
    ("2026-10-25", "Europe/Brussels", 25),
])
async def test_real_recorder_carry_in_midnight_and_terminal_gap(day, zone, hours):
    lo, hi = es._green_day_bounds(day, ZoneInfo(zone))
    assert hi - lo == hours * 3600
    scope = {day: _scope(lo, hi)}
    quotes = _quotes(lo, hi)
    # This can be a previous occupant of the entity alias. Its actual
    # observation predates the current registry record and the target day.
    assert (await _read(scope, [(lo - 21600, quotes)]))[day] is None
    assert (await _read(scope, [(lo, quotes)]))[day] == pytest.approx(.3)
    assert (await _read(scope, [(lo, quotes[:-1])]))[day] is None


async def test_real_recorder_adjacent_day_does_not_supply_quotes():
    first, second = "2026-01-01", "2026-01-02"
    lo, mid = es._green_day_bounds(first, dt.UTC)
    _, hi = es._green_day_bounds(second, dt.UTC)
    scopes = {first: _scope(lo, mid), second: _scope(mid, hi)}
    assert await _read(scopes, [
        (lo + 3600, _quotes(lo, mid) + _quotes(mid, hi)),
    ]) == {first: pytest.approx(.3), second: None}
