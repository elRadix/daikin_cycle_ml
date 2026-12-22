"""HA Recorder must never interpret sidecar day scoping as a meter reset."""
from datetime import datetime, timedelta, UTC
import inspect
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from homeassistant.components.recorder.db_schema import Base, StateAttributes, States, StatesMeta
from homeassistant.components.sensor import recorder as ha_sensor_recorder
from homeassistant.core import State
from homeassistant.helpers.recorder import DATA_INSTANCE

from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml import coordinator as cm, sensor
from custom_components.daikin_cycle_ml.storage.db import CycleDB

ENTITY = "sensor.wp_energy"
DAY = datetime(2026, 12, 22, tzinfo=UTC)
META = {"state_class": "total_increasing", "device_class": "energy", "unit_of_measurement": "kWh"}


def _real_compiled_sum(monkeypatch, states):
    """Use real Recorder SQLite history and the production sensor compiler.

    Only absent preexisting statistics/cache queries are replaced, as this
    synthetic recorder database has never compiled a statistics interval.
    """
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            meta = StatesMeta(entity_id=ENTITY)
            session.add(meta)
            session.flush()
            for state in states:
                attrs = StateAttributes(shared_attrs=json.dumps(dict(state.attributes)))
                session.add(attrs)
                session.flush()
                session.add(States(state=state.state, last_updated_ts=state.last_updated.timestamp(),
                                   metadata_id=meta.metadata_id, attributes_id=attrs.attributes_id))
            session.commit()
        instance = SimpleNamespace(
            states_meta_manager=SimpleNamespace(get_many=lambda *_: {ENTITY: 1}),
            states_manager=SimpleNamespace(oldest_ts=states[0].last_updated.timestamp()-60),
            database_engine=SimpleNamespace(optimizer=SimpleNamespace(slow_dependent_subquery=False)),
            entity_filter=None,
        )
        class RecorderHass:
            pass
        hass = RecorderHass()
        hass.states = SimpleNamespace(all=lambda *_: [states[-1]])
        hass.data = {DATA_INSTANCE: instance}
        monkeypatch.setattr(ha_sensor_recorder.statistics, "get_metadata_with_session", lambda *_a, **_kw: {})
        monkeypatch.setattr(ha_sensor_recorder.statistics, "get_latest_short_term_statistics_with_session",
                            lambda *_a, **_kw: {})
        with Session(engine) as session:
            compile_stats = ha_sensor_recorder.compile_statistics
            units = {"custom_units_for_entities": {}} if "custom_units_for_entities" in inspect.signature(
                compile_stats).parameters else {}
            compiled = compile_stats(
                hass, session, states[0].last_updated, states[-1].last_updated+timedelta(seconds=30), **units)
        return compiled.platform_stats[0]["stat"]["sum"]
    finally:
        engine.dispose()


async def test_real_recorder_alias_shift_reload_and_midnight(monkeypatch, tmp_path):
    db = CycleDB(str(tmp_path / "dcmscope.db"))
    await db.async_open()
    await db.async_initialize()
    try:
        start = DAY.timestamp()
        payload = {"version":1,"day":"2026-12-22","zone":"UTC","start":start,"end":start+86400,
                   "through":start+3600,"modes":{"heating":{"el":.5,"duration_s":1800.0}}}
        await db.async_set_model_state("unpaired_energy_acc.2026-12-22", payload)
        clock = DAY + timedelta(hours=12)
        monkeypatch.setattr(cm, "time", SimpleNamespace(time=lambda: clock.timestamp()))
        def make_coord(zone):
            c = DaikinCycleMLCoordinator.__new__(DaikinCycleMLCoordinator)
            c.hass = SimpleNamespace(config=SimpleNamespace(time_zone=zone))
            c.db, c.power_sensor, c.options = db, "sensor.power", {}
            c._unpaired_ledger = None
            return c

        c = make_coord("UTC")
        c._maybe_reset_daily_accumulators(clock.timestamp())
        c._energy_hwm["heating"]["el"] = 1.0
        await c._prepare_unpaired(clock.timestamp())
        states = []

        def capture(expect, observed):
            amount = sensor._value_energy_total_kwh("el")(None,c)
            attrs = sensor._attrs_energy_snapshot(None,c)
            assert amount == expect
            assert attrs.get("total_observed_el_kwh") == observed
            states.append(State(ENTITY,str(amount),{**attrs,**META},last_updated=clock))

        capture(1.0,1.5)
        clock += timedelta(minutes=1)
        c.hass.config.time_zone = "Etc/UTC"
        # Even before the next refresh an equivalent alias cannot hide valid evidence.
        capture(1.0,1.5)
        await c._prepare_unpaired(clock.timestamp())
        clock += timedelta(minutes=1)
        capture(1.0,1.5)
        c = make_coord("Etc/UTC")
        c._maybe_reset_daily_accumulators(clock.timestamp())
        c._energy_hwm["heating"]["el"] = 1.0
        # Early startup before the sidecar restore cannot depress Recorder state.
        clock += timedelta(minutes=1)
        capture(1.0,None)
        await c._prepare_unpaired(clock.timestamp())
        clock += timedelta(minutes=1)
        capture(1.0,1.5)
        c.hass.config.time_zone = "Europe/Brussels"
        clock += timedelta(minutes=1)
        capture(1.0,None)  # genuine shift, even before refresh
        await c._prepare_unpaired(clock.timestamp())
        clock += timedelta(minutes=1)
        c._energy_hwm["heating"]["el"] = 2.0
        capture(2.0,None)
        c.hass.config.time_zone = "UTC"
        clock += timedelta(minutes=1)
        await c._prepare_unpaired(clock.timestamp())
        capture(2.0,2.5)
        clock = DAY+timedelta(days=1,minutes=1)
        c._maybe_reset_daily_accumulators(clock.timestamp())
        c._energy_hwm["heating"]["el"] = .25
        await c._prepare_unpaired(clock.timestamp())
        capture(.25,None)
        assert _real_compiled_sum(monkeypatch,states) == pytest.approx(1.25)
    finally:
        await db.async_close()
