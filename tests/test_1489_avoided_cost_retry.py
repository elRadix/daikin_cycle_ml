"""Late prices are valued once, using the original finalized savings and day."""
import asyncio
import datetime as dt
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from freezegun import freeze_time
from homeassistant.components.recorder import history
from homeassistant.core import State
from homeassistant.helpers import entity_registry as er, recorder

from custom_components.daikin_cycle_ml import control_ledger, energy_statistics as es, price_cost_tracker, savings_tracker
from custom_components.daikin_cycle_ml.storage.db import CycleDB

DAY = "2026-01-02"
METER = {"heat_pump": "sensor.hp", "solar": [], "export": []}


@pytest.fixture(autouse=True)
def _reference_day():
    with freeze_time("2026-01-03T00:00:00Z", real_asyncio=True):
        yield


def _registered_price(hass, unique_id="tariff"):
    registry = er.async_get(hass)
    entity = registry.async_get_or_create("sensor", "test", unique_id, suggested_object_id="price")
    # HA registry dataclass factories may capture real utcnow before freezegun.
    registered = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    object.__setattr__(entity, "created_at", registered)
    object.__setattr__(entity, "modified_at", registered)
    assert entity.entity_id == "sensor.price"
    hass.states.async_set(entity.entity_id, "0.2", {"unit_of_measurement":"EUR/kWh"})
    return entity


def _audited_history(hass, monkeypatch, events):
    class Recorder:
        async def async_add_executor_job(self, func, *args):
            return func(*args)

    def read(_hass, start, end, entity_ids, *, include_start_time_state, significant_changes_only):
        if "sensor.price" not in entity_ids:
            return {entity: [] for entity in entity_ids}
        assert not include_start_time_state and not significant_changes_only
        assert entity_ids == ["sensor.price"]
        return {"sensor.price":[State(
            "sensor.price", value, {"unit_of_measurement": unit, **bounds},
            last_updated=dt.datetime.fromtimestamp(ts, dt.UTC),
        ) for ts, value, unit, bounds in events]}

    # The price fixture has no temperature history. Background DHW reads
    # must stay in the fixture instead of opening a real Recorder session.
    def changes(_hass, start_time, end_time, entity_id, *args, **kwargs):
        assert entity_id and entity_id != "sensor.price"
        return {entity_id: []}

    monkeypatch.setattr(history, "state_changes_during_period", changes)
    monkeypatch.setattr(hass.config, "components", hass.config.components | {"recorder"})
    monkeypatch.setattr(history, "get_significant_states", read)
    monkeypatch.setattr(recorder, "get_instance", lambda _hass: Recorder())


async def test_price_fixture_isolates_background_temperature_reads(hass, monkeypatch):
    from custom_components.daikin_cycle_ml.dhw_usage import _recorder_points

    _audited_history(hass, monkeypatch, [_event(100, .2)])
    for attr in (False, True):
        assert await _recorder_points(hass, "sensor.temperature", attr, 10, 200) == []
    result = history.get_significant_states(
        hass, None, None, entity_ids=["sensor.price"], include_start_time_state=False, significant_changes_only=False)
    assert result["sensor.price"][0].state == "0.2"


def _event(ts, price, unit="EUR/kWh"):
    return (ts, str(price), unit, {"start":dt.datetime.fromtimestamp(ts, dt.UTC).isoformat(),
                                   "end":dt.datetime.fromtimestamp(ts + 3600, dt.UTC).isoformat()})


@pytest.mark.parametrize("price", [.395, 0.0, -.2])
async def test_late_price_and_heat_cost_recover_once_across_restart(hass, monkeypatch, tmp_path, price):
    start = dt.datetime.fromisoformat(DAY).replace(tzinfo=dt.UTC).timestamp()
    hass.config.currency = "EUR"
    _registered_price(hass)
    events = []
    _audited_history(hass, monkeypatch, events)
    points = AsyncMock(return_value=[(start,.2), (start + 23*3600, None)])
    monkeypatch.setattr(control_ledger, "_points", points)
    monkeypatch.setattr(es, "meters", lambda *_: METER)
    monkeypatch.setattr(es, "_hourly", AsyncMock(return_value={
        "sensor.hp": {start + i*3600: 1.0 for i in range(-1, 24)}
    }))
    lines = {"import_price":{"entity":"sensor.price"}}
    by_day = {DAY:{"all":{"data":{"el_kwh":24, "th_kwh":96}}}}

    async def open_db():
        db = CycleDB(tmp_path / "avoided.db")
        await db.async_open()
        await db.async_initialize()
        return db

    async def refresh(db, saved):
        c = SimpleNamespace(db=db, energy_setup={"lines":lines}, options={})
        await price_cost_tracker.async_update(hass,c,final=[DAY],by_day=by_day,tz=dt.UTC)
        return await es.async_update(hass,c,final=[DAY],by_day=by_day,blocks={DAY:{"saved_kwh": saved}},tz=dt.UTC)

    db = await open_db()
    try:
        first = await refresh(db, 2.)
        assert first["through"] == DAY
        assert first["days_savings_kwh"] == 1 and first["savings_kwh"] == 2.
        assert first["days_avoided_cost"] == first["days_heat_cost"] == 0
        assert DAY in first["pending_heat_cost"]
    finally:
        await db.async_close()

    points.return_value = [(start,price)]
    events.extend(_event(start + i * 3600, price) for i in range(24))
    db = await open_db()
    try:
        after = await refresh(db, 200.)
        assert after["avoided_cost"] == pytest.approx(2*price)
        assert after["heat_cost"] == pytest.approx(24*price)
        assert after["days_avoided_cost"] == after["days_heat_cost"] == after["days_savings_kwh"] == 1
        assert after["savings_kwh"] == 2. and after["through"] == DAY
        assert DAY in first["pending_avoided_cost"]
        assert "pending_avoided_cost" not in after and "pending_heat_cost" not in after
        assert await refresh(db, 200.) == after
    finally:
        await db.async_close()


async def test_retry_scope_expiry_and_no_reclassification_of_legacy_days(hass, monkeypatch, tmp_path):
    start = dt.datetime.fromisoformat(DAY).replace(tzinfo=dt.UTC).timestamp()
    hass.config.currency = "EUR"
    _registered_price(hass)
    points = AsyncMock(return_value=[])
    monkeypatch.setattr(control_ledger, "_points", points)
    monkeypatch.setattr(es, "meters", lambda *_: METER)
    db = CycleDB(tmp_path / "expiry.db")
    await db.async_open()
    try:
        await db.async_initialize()
        c = SimpleNamespace(db=db, energy_setup={"lines":{"import_price":{"entity":"sensor.price"}}}, options={})
        old = "2026-01-01"
        legacy = {"v":1, "through":old, "first_day":old,
                  "savings_kwh":3., "avoided_cost":.4, "heat_cost":0., "green_kwh":0.,
                  "days_savings_kwh":1, "days_avoided_cost":1, "days_heat_cost":0, "days_green_kwh":0}
        await db.async_set_model_state(es.TOTALS_KEY, legacy)
        async def refresh(final, tz=dt.UTC):
            return await es.async_update(hass,c,final=final,by_day={d:{} for d in final},
                                         blocks={d:{"saved_kwh":2.} for d in final},tz=tz)
        first = await refresh([old, DAY])
        assert first["pending_avoided_cost"].keys() == {DAY}
        points.return_value = [(start-86400,.5)]
        c.options["price_adder"] = .1
        other_formula = await refresh([old, DAY])
        assert other_formula["days_avoided_cost"] == 1 and other_formula["avoided_cost"] == .4
        c.options.clear()
        other_zone = await refresh([old, DAY], ZoneInfo("Europe/Brussels"))
        assert DAY in other_zone["pending_avoided_cost"]
        assert other_zone["days_avoided_cost"] == 1
        later = "2026-03-03"  # 60 days later: original retry is now outside its window
        with freeze_time("2026-03-04T00:00:00Z", real_asyncio=True):
            expired = await refresh([old, DAY, later])
        assert "pending_avoided_cost" not in expired
        assert expired["days_avoided_cost"] == 2 and expired["avoided_cost"] == 1.4
        assert expired["days_savings_kwh"] == 3 and expired["savings_kwh"] == 7.
    finally:
        await db.async_close()


async def test_immediately_complete_price_still_booked_once(hass, monkeypatch, tmp_path):
    start = dt.datetime.fromisoformat(DAY).replace(tzinfo=dt.UTC).timestamp()
    monkeypatch.setattr(control_ledger, "_points", AsyncMock(return_value=[(start,.2)]))
    monkeypatch.setattr(es, "meters", lambda *_: METER)
    db = CycleDB(tmp_path / "complete.db")
    await db.async_open()
    try:
        await db.async_initialize()
        await db.async_set_model_state(
            price_cost_tracker.STATE_KEY,
            {"days": {DAY:{"cost":4.8, "expected_hours":24, "priced_hours":24}}},
        )
        c = SimpleNamespace(db=db, energy_setup={"lines":{"import_price":{"entity":"sensor.price"}}}, options={})
        async def refresh():
            return await es.async_update(hass,c,final=[DAY],by_day={DAY:{}},blocks={DAY:{"saved_kwh":2.}},tz=dt.UTC)
        first = await refresh()
        assert first["avoided_cost"] == .4 and first["days_avoided_cost"] == 1
        assert first["heat_cost"] == 4.8 and first["days_heat_cost"] == 1
        assert "pending_avoided_cost" not in first and "pending_heat_cost" not in first
        assert await refresh() == first
    finally:
        await db.async_close()


@pytest.mark.parametrize("scenario", ["registry", "units", "current_wrong_unit", "no_recorder", "malformed_history", "unknown", "change_only", "early_terminal", "conflict", "changed_while_reading", "read_error"])
async def test_retry_rejects_reused_identity_or_ambiguous_units(hass, monkeypatch, tmp_path, scenario):
    hass.config.currency = "EUR"
    entity = _registered_price(hass)
    start = dt.datetime.fromisoformat(DAY).replace(tzinfo=dt.UTC).timestamp()
    points = AsyncMock(return_value=[])
    monkeypatch.setattr(control_ledger, "_points", points)
    monkeypatch.setattr(es, "meters", lambda *_: METER)
    events = []
    _audited_history(hass, monkeypatch, events)
    db = CycleDB(tmp_path / "identity.db")
    await db.async_open()
    try:
        await db.async_initialize()
        c = SimpleNamespace(db=db, energy_setup={"lines":{"import_price":{"entity":"sensor.price"}}}, options={})
        async def refresh():
            return await es.async_update(hass,c,final=[DAY],by_day={DAY:{}},blocks={DAY:{"saved_kwh":2.}},tz=dt.UTC)
        first = await refresh()
        assert DAY in first["pending_avoided_cost"]
        events.extend(_event(start + i * 3600, .395) for i in range(24))
        if scenario == "registry":
            er.async_get(hass).async_remove(entity.entity_id)
            hass.states.async_remove(entity.entity_id)
            _registered_price(hass, "replacement-tariff")
        elif scenario == "units":
            events[1] = _event(start + 3600, .395, "USD/kWh")
        elif scenario == "current_wrong_unit":
            hass.states.async_set(entity.entity_id, "0.395", {"unit_of_measurement":"USD/kWh"})
        elif scenario == "no_recorder":
            hass.config.components.remove("recorder")
        elif scenario == "malformed_history":
            monkeypatch.setattr(history, "get_significant_states", lambda *_, **_k: {"sensor.price":[{}]})
        elif scenario == "unknown":
            events[1] = _event(start + 3600, "unknown")
        elif scenario == "change_only":
            events[:] = [(start, "0.30", "EUR/kWh", {}), (start + 3600, "0.2958", "EUR/kWh", {})]
        elif scenario == "early_terminal":
            del events[-1]
        elif scenario == "conflict":
            events.append(_event(start, .2958))
        elif scenario == "changed_while_reading":
            old_read = history.get_significant_states
            def edited(*args, **kwargs):
                c.options["price_adder"] = .1
                return old_read(*args, **kwargs)
            monkeypatch.setattr(history, "get_significant_states", edited)
        else:
            def failed(*args, **kwargs):
                raise OSError("Temporary recorder outage")
            monkeypatch.setattr(history, "get_significant_states", failed)
        res = await refresh()
        assert res["days_avoided_cost"] == 0 and res["avoided_cost"] == 0
        assert DAY in res["pending_avoided_cost"] and res["days_savings_kwh"] == 1
    finally:
        await db.async_close()



@pytest.mark.parametrize("scenario", ["expiry", "zone", "midnight"])
async def test_pending_retry_uses_live_ha_calendar(hass, monkeypatch, scenario):
    hass.config.time_zone = "UTC"
    hass.config.currency = "EUR"
    _registered_price(hass)
    start = dt.datetime.fromisoformat(DAY).replace(tzinfo=dt.UTC).timestamp()
    monkeypatch.setattr(control_ledger, "_points", AsyncMock(return_value=[]))
    monkeypatch.setattr(es, "meters", lambda *_: METER)
    events = []
    _audited_history(hass, monkeypatch, events)
    original_history = history.get_significant_states
    initial = "2026-03-03T23:59:59Z" if scenario == "midnight" else "2026-03-04T00:00:00Z"
    db = CycleDB(":memory:")
    await db.async_open()
    try:
        await db.async_initialize()
        c = SimpleNamespace(db=db, energy_setup={"lines":{"import_price":{"entity":"sensor.price"}}}, options={})

        async def refresh():
            return await es.async_update(hass,c,final=[DAY],by_day={DAY:{}},blocks={DAY:{"saved_kwh":2.}},tz=dt.UTC)

        first = await refresh()
        assert DAY in first["pending_avoided_cost"]
        events.extend(_event(start + i * 3600, .395) for i in range(24))
        if scenario == "zone":
            def change_zone(*args, **kwargs):
                hass.config.time_zone = "Europe/Brussels"
                return original_history(*args, **kwargs)

            monkeypatch.setattr(history, "get_significant_states", change_zone)
            result = await refresh()
            assert DAY in result["pending_avoided_cost"]
        else:
            with freeze_time(initial, real_asyncio=True) as frozen:
                if scenario == "midnight":
                    def cross_midnight(*args, **kwargs):
                        frozen.move_to("2026-03-04T00:00:00Z")
                        return original_history(*args, **kwargs)

                    monkeypatch.setattr(history, "get_significant_states", cross_midnight)
                # Reports remain stale, with no newer finalized day to advance through.
                result = await refresh()
            assert "pending_avoided_cost" not in result
        assert result["avoided_cost"] == result["days_avoided_cost"] == 0
        assert result["savings_kwh"] == 2 and result["through"] == DAY
    finally:
        await db.async_close()


async def test_periodic_refresh_and_reset_do_not_overlap(hass, monkeypatch, tmp_path):
    db = CycleDB(tmp_path / "lock.db")
    await db.async_open()
    try:
        await db.async_initialize()
        entered = asyncio.Event()
        release = asyncio.Event()
        second_attempt = asyncio.Event()
        calls = []
        entered_second = asyncio.Event()
        c = SimpleNamespace(db=db)

        async def simulated_refresh(_hass, coord, *, now, reset):
            if reset:
                entered_second.set()
            stored = await coord.db.async_get_model_state(es.TOTALS_KEY)
            calls.append((reset, stored))
            if not reset:
                entered.set()
                await release.wait()
            value = (stored or 0) + 1
            await coord.db.async_set_model_state(es.TOTALS_KEY, value)
            return {"value": value}

        monkeypatch.setattr(savings_tracker, "_refresh_locked", simulated_refresh)

        async def admin_reset():
            second_attempt.set()
            return await savings_tracker.async_refresh(hass, c, reset=True)

        task1 = asyncio.create_task(savings_tracker.async_refresh(hass, c))
        await entered.wait()
        task2 = asyncio.create_task(admin_reset())
        await second_attempt.wait()
        await asyncio.sleep(0)
        try:
            assert not entered_second.is_set() and calls == [(False,None)]
        finally:
            release.set()
        assert await asyncio.gather(task1, task2) == [{"value":1},{"value":2}]
        assert calls == [(False,None),(True,1)]
        assert await db.async_get_model_state(es.TOTALS_KEY) == 2
    finally:
        await db.async_close()


def test_only_explicit_nordpool_rows_and_civil_end():
    tz = ZoneInfo("Europe/Brussels")
    for day, size in (("2026-03-29",23),("2026-10-25",25)):
        lo, hi = es._green_day_bounds(day,tz)
        rows = [{**_event(lo+i*3600,.4)[3], "value":.4} for i in range(size)]
        invalid = [{"start":"not a timestamp","end":rows[0]["end"],"value":.4},
                   {"start":"2026-03-29T00:00:00","end":rows[0]["end"],"value":.4},
                   {"start":rows[0]["start"],"value":.4},
                   "not a row"]
        quotes = es._declared_quotes("nordpool","unknown",{"raw_today":rows+invalid, "raw_tomorrow":123})
        assert len(quotes) == size
        # Identical republishing and quotes outside the day are harmless.
        assert es._mean_declared_quotes(set(quotes + quotes + [(lo-3600,lo,.1)]),lo,hi) == pytest.approx(.4)
        assert es._mean_declared_quotes(set(quotes[:-1]),lo,hi) is None
        assert es._mean_declared_quotes(set(quotes) | {(lo,lo+1800,.5)},lo,hi) is None


@pytest.mark.parametrize(("field", "conflict", "matching"), [
    ("currency", "GBP", "EUR"),
    ("unit", "GBP/kWh", "€/kWh"),
    ("unit_of_measurement", "ct/kWh", "EUR/kWh"),
])
async def test_nested_quote_denomination_poison_entire_recorded_day(hass, monkeypatch, tmp_path, field, conflict, matching):
    """A conflicting duplicate must not disappear behind another complete quote list."""
    hass.config.currency = "EUR"
    registry = er.async_get(hass)
    entity = registry.async_get_or_create("sensor", "nordpool", "nested-proof", suggested_object_id="price")
    registered = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    object.__setattr__(entity, "created_at", registered)
    object.__setattr__(entity, "modified_at", registered)
    hass.states.async_set(entity.entity_id, ".25", {"unit_of_measurement": "EUR/kWh"})
    start = dt.datetime.fromisoformat(DAY).replace(tzinfo=dt.UTC).timestamp()
    rows = [{**_event(start+i*3600, .25)[3], "value": .25, field: matching} for i in range(24)]
    # Good list plus conflicting duplicate in a separate actual observation.
    bad = [dict(row) for row in rows]
    bad[0][field] = conflict
    events = []
    _audited_history(hass, monkeypatch, events)
    points = AsyncMock(return_value=[])
    monkeypatch.setattr(control_ledger, "_points", points)
    monkeypatch.setattr(es, "meters", lambda *_: METER)
    db = CycleDB(tmp_path / "nested.db")
    await db.async_open()
    try:
        await db.async_initialize()
        c = SimpleNamespace(db=db, energy_setup={"lines":{"import_price":{"entity":entity.entity_id}}}, options={})
        src = control_ledger.price_source(c)
        assert src is not None
        async def refresh():
            return await es.async_update(hass,c,final=[DAY],by_day={DAY:{}},blocks={DAY:{"saved_kwh":2.}},tz=dt.UTC)
        first = await refresh()
        assert DAY in first["pending_avoided_cost"] and first["days_avoided_cost"] == 0
        events.extend([
            (start, ".25", "EUR/kWh", {"raw_today": rows}),
            (start+3600, ".25", "EUR/kWh", {"raw_today": bad}),
        ])
        rejected = await refresh()
        assert DAY in rejected["pending_avoided_cost"] and rejected["days_avoided_cost"] == 0
        hourly = {start+i*3600: .25 for i in range(24)}
        assert await price_cost_tracker._verified_day_currencies(hass,src,[DAY],dt.UTC,hourly) == {}
        assert es._declared_quotes("nordpool",".25", {"unit_of_measurement":"EUR/kWh","raw_today":bad}) is None
        # The next Recorder read supplies complete consistent evidence only.
        events.pop()
        assert await price_cost_tracker._verified_day_currencies(hass,src,[DAY],dt.UTC,hourly) == {DAY:"EUR"}
        restored = await refresh()
        assert restored["days_avoided_cost"] == 1 and restored["avoided_cost"] == pytest.approx(.5)
        assert restored["days_savings_kwh"] == 1 and restored["savings_kwh"] == 2.
        assert "pending_avoided_cost" not in restored and await refresh() == restored
    finally:
        await db.async_close()


def test_nested_top_level_currency_conflict_is_not_an_empty_observation():
    row = _event(dt.datetime(2026, 1, 2, tzinfo=dt.UTC).timestamp(), .25)[3]
    assert es._declared_quotes("test",".25", {**row, "unit_of_measurement":"EUR/kWh","currency":"GBP"}) is None
    assert es._declared_quotes("test",".25", {**row, "unit_of_measurement":"EUR/kWh","unit":"GBP/kWh"}) is None
    assert es._declared_quotes("test",".25", {**row, "unit_of_measurement":"€/kWh","unit":"EUR/kWh"})
