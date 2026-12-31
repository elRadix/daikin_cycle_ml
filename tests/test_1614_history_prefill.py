"""#1614: the hot-water history is filled once from everything Home Assistant still has."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import AsyncMock

import pytest
from homeassistant.core import State

from custom_components.daikin_cycle_ml import dhw_history_prefill as hp
from custom_components.daikin_cycle_ml import dhw_history_repair as hr
from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from tests.test_1614_tank_stock import DATA, T0, samples
from tests.test_508_period_reports_coordinator import _mk_db

NOW = T0 + DATA["end"] * 60 + 60
SENSOR = "sensor.espaltherma_dhw_tank_temp_r5t"
LIVE_FROM = T0 + 60 * 86400


class Recorder:
    """Readings since ``LIVE_FROM`` and the hourly statistics of nine weeks."""

    asked: dict[str, Any]

    def __init__(self) -> None:
        self.asked, self.offset = {}, 0.0

    async def async_add_executor_job(self, fn: Any, *args: Any) -> Any:
        return fn(*args)

    def states(self, _hass: Any, start: Any, _end: Any, entity: str, *_a: Any) -> dict[str, list[State]]:
        self.asked["states"] = start.timestamp()
        return {entity: [State(entity, str(t), last_updated=dt.datetime.fromtimestamp(T0 + m * 60, dt.UTC))
                         for m, t, _ in DATA["points"] if T0 + m * 60 >= LIVE_FROM]}

    def hours(self, _hass: Any, start: Any, _end: Any, ids: set[str], period: str, units: Any, types: Any) -> dict[str, Any]:
        assert (period, units, types) == ("hour", {"temperature": "°C"}, {"mean", "min", "max"})
        self.asked["hours"] = ids
        rows = [dict(start=T0 + h * 3600, mean=m + self.offset, min=lo + self.offset, max=hi + self.offset)
                for h, m, lo, hi in DATA["hourly"] if T0 + h * 3600 >= start.timestamp()]
        return {next(iter(ids)): [*rows, dict(start=NOW, mean=None, min=None, max=None)]}


@pytest.fixture
async def recorder(hass: Any, monkeypatch: pytest.MonkeyPatch) -> Recorder:
    from homeassistant.components.recorder import history, statistics
    from homeassistant.helpers import recorder as rec
    fake = Recorder()
    await hass.config.async_set_time_zone("UTC")
    hass.config.components.add("recorder")
    monkeypatch.setattr(rec, "get_instance", lambda _h: fake)
    monkeypatch.setattr(history, "state_changes_during_period", fake.states)
    monkeypatch.setattr(statistics, "statistics_during_period", fake.hours)
    return fake


@pytest.fixture
async def usage(hass: Any, recorder: Recorder, tmp_path: Any) -> Any:
    db = await _mk_db(tmp_path)
    conn = db._require()
    await ds.migrate_v36(conn)
    for start, length, kw, heater in DATA["runs"]:
        await conn.execute(
            "INSERT INTO cycles (start_ts, end_ts, duration_s, mode, thermal_kw_avg, buh_used, is_transient) "
            "VALUES (?, ?, ?, 'dhw', ?, ?, 0)", (T0 + start, T0 + start + length, length, kw, heater))
    await ds.insert(conn, [(NOW - 3600 + m * 60, 57.0, tank.OBSERVED) for m in range(60)])
    await db.async_set_model_state(hr.MARKER, {"completed": True})
    hass.states.async_set(SENSOR, "57.0")
    monitor = du.DhwUsage(hass, NS(db=db, options={"energy_tank": 230}, source_entity="sensor.mono", individual_prefix="espaltherma"))
    yield monitor
    await db.async_close()


async def test_nine_weeks_come_from_readings_and_statistics(usage: Any, recorder: Recorder) -> None:
    assert await usage.prefill.async_run(NOW) is True
    rows = await ds.fetch(usage._conn(), 0)
    assert recorder.asked == {"states": hp.dprof.history_start(dt.datetime.fromtimestamp(NOW, dt.UTC).date(), dt.UTC), "hours": {SENSOR}}
    assert rows[0][0] <= hp.dprof.history_start(dt.datetime.fromtimestamp(NOW, dt.UTC).date(), dt.UTC) + 7200 and rows[0][2] & tank.HOURLY
    assert not any(f & tank.HOURLY for ts, _, f in rows if ts > LIVE_FROM + 7200)    # readings come first
    assert [r for r in rows if r[0] >= NOW - 3600] == [(NOW - 3600 + m * 60, 57.0, tank.OBSERVED) for m in range(60)]
    assert usage.prefill.result["hours"] > 1000 and usage.prefill.result["readings"] > 8000
    # The pattern and the stock are learned again from all of it.
    usage.async_advise = AsyncMock(return_value={})
    profile = await usage.async_learn(NOW)
    assert profile["days"] >= 45 and all(row["confidence"] == "high" for row in profile["weekdays"].values())
    assert await usage.prefill.async_run(NOW + 9999) is False
    again = hp.HistoryPrefill(usage)                                 # after a restart
    assert await again.async_run(NOW) is False and again.result["completed"]
    assert await again.async_run(NOW + 9999) is False


async def test_it_waits_for_the_repair_and_the_sensor(usage: Any, hass: Any) -> None:
    db = usage.coordinator.db
    await db.async_set_model_state(hr.MARKER, {})
    assert await usage.prefill.async_run(NOW) is False and await usage.prefill.async_run(NOW + 60) is False
    await db.async_set_model_state(hr.MARKER, {"completed": True})
    hass.states.async_remove(SENSOR)
    assert await usage.prefill.async_run(NOW + hp.RETRY_S) is False and usage.prefill.result is None
    hass.config.components.remove("recorder")
    hass.states.async_set(SENSOR, "57.0")
    assert await usage.prefill.async_run(NOW + 2 * hp.RETRY_S) is False
    assert not usage.prefill.result["completed"] and usage.prefill.result["hours"] == 0
    assert usage.prefill.result["retry_after"] == NOW + 2 * hp.RETRY_S + hp.EMPTY_RETRY_S


@pytest.mark.parametrize(("offset", "sensor", "used"), [(0.0, True, True), (6.0, True, False), (0.0, False, False)])
async def test_a_combined_sensor_borrows_only_the_same_probe(
    usage: Any, hass: Any, recorder: Recorder, monkeypatch: pytest.MonkeyPatch, offset: float, sensor: bool, used: bool,
) -> None:
    async def points(*_a: Any) -> list[Any]:
        return [(T0 + m * 60, t) for m, t, _ in DATA["points"] if T0 + m * 60 >= LIVE_FROM]

    monkeypatch.setattr(du, "_recorder_points", points)
    recorder.offset = offset
    await usage.coordinator.db.async_set_model_state(
        ds.BACKFILL_MARKER, {"completed": True, "entity": "sensor.mono", "attribute": True})
    if not sensor:
        hass.states.async_remove(SENSOR)
    assert await usage.prefill.async_run(NOW) is True
    assert usage.prefill.result["entity"] == "sensor.mono" and (usage.prefill.result["hours"] > 1000) is used


async def test_the_minute_tick_learns_after_the_fill(usage: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[str] = []
    for name in ("async_sample", "async_judge_schedule", "_readvise", "_load_runs"):
        monkeypatch.setattr(usage, name, AsyncMock(return_value=True))
    monkeypatch.setattr(usage, "async_learn", AsyncMock(side_effect=lambda *_: ran.append("learn")))
    monkeypatch.setattr(usage, "refresh", lambda _now: None)
    monkeypatch.setattr(usage.room, "async_update", AsyncMock())
    monkeypatch.setattr(usage.one_off, "async_tick", AsyncMock())
    monkeypatch.setattr(usage, "_maybe_backfill", AsyncMock(return_value=False))
    monkeypatch.setattr(usage.prefill, "async_run", AsyncMock(return_value=True))
    usage.profile_ts = usage.schedule_ts = du.time.time()  # current, no rollback
    monkeypatch.setattr(du, "_day_of", lambda _ts: ("x", 0))
    monkeypatch.setattr(usage.sources, "async_update", AsyncMock())
    await usage._on_interval()
    assert ran == ["learn"]


async def test_the_monitor_keeps_the_learned_stock(usage: Any) -> None:
    sized = await usage._measured_draws(samples())
    assert usage.stock["litres"] == 230 and usage.stock["runs"] >= 4 and any(d.get("small") for d in sized)


@pytest.mark.parametrize("name", ["async_sample", "prefill"])
async def test_a_tick_that_meets_a_closed_database_stops_quietly(
    usage: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, name: str,
) -> None:
    """Home Assistant can stop while the minute tick still reads history."""
    async def closing(*_a: Any) -> bool:
        await usage.coordinator.db.async_close()
        usage._conn()
        return True

    async def fill(*_a: Any) -> bool:
        await usage.coordinator.db.async_close()
        return True

    if name == "prefill":
        monkeypatch.setattr(usage, "async_sample", AsyncMock())
        monkeypatch.setattr(usage.repair, "async_run", AsyncMock(return_value=False))
        monkeypatch.setattr(usage, "_maybe_backfill", AsyncMock(return_value=False))
        monkeypatch.setattr(usage.prefill, "async_run", fill)
    else:
        monkeypatch.setattr(usage, name, closing)
    learn = AsyncMock()
    monkeypatch.setattr(usage, "async_learn", learn)
    monkeypatch.setattr(usage.sources, "async_update", AsyncMock())
    await usage._on_interval()
    learn.assert_not_awaited()
    assert "hot-water" not in "".join(r.message for r in caplog.records if r.levelname == "WARNING")


async def test_old_empty_marker_retries_and_finds_unique_proven_alias(usage, hass, recorder, monkeypatch):
    db = usage.coordinator.db
    await db.async_set_model_state(hp.MARKER, {"completed": True, "hours": 0})
    await db.async_set_model_state(ds.BACKFILL_MARKER,
                                  {"completed": True, "entity": "sensor.mono", "attribute": True})
    alias = "sensor.other_dhw_tank_temp"
    hass.states.async_set(alias, "57")
    async def points(*_a):
        return [(T0 + m * 60, t) for m, t, _ in DATA["points"] if T0 + m * 60 >= LIVE_FROM]
    native = hp._statistics
    async def statistics_for(hass, entity, start, end):
        return await native(hass, entity, start, end) if entity == SENSOR else []
    monkeypatch.setattr(du, "_recorder_points", points)
    monkeypatch.setattr(hp, "_statistics", statistics_for)
    assert await usage.prefill.async_run(NOW)
    assert usage.prefill.result["completed"] and usage.prefill.result["hours"] > 1000
    assert (await db.async_get_model_state(hp.MARKER))["checked_v2"]


async def test_ambiguous_statistics_not_imported_and_retry_persisted(usage, hass, recorder, monkeypatch):
    db = usage.coordinator.db
    await db.async_set_model_state(ds.BACKFILL_MARKER,
                                  {"completed": True, "entity": "sensor.mono", "attribute": True})
    hass.states.async_set("sensor.other_dhw_tank_temp", "57")
    async def points(*_a):
        return [(T0 + m * 60, t) for m, t, _ in DATA["points"] if T0 + m * 60 >= LIVE_FROM]
    monkeypatch.setattr(du, "_recorder_points", points)
    assert await usage.prefill.async_run(NOW)
    assert not usage.prefill.result["completed"] and usage.prefill.result["hours"] == 0
    assert not any(f & tank.HOURLY for _, _, f in await ds.fetch(usage._conn(), 0))
    later = hp.HistoryPrefill(usage)
    assert not await later.async_run(NOW + hp.RETRY_S)
    hass.states.async_remove("sensor.other_dhw_tank_temp")
    assert await later.async_run(NOW + hp.EMPTY_RETRY_S)
    assert later.result["completed"] and later.result["hours"] > 1000


def test_reconstructed_minutes_cannot_corroborate_a_sensor():
    hours = [hp.hourly.Row(T0 + h * 3600, 40, 35, 45) for h in range(24)]
    rebuilt = [(r.start + m * 60, 40, tank.HOURLY) for r in hours for m in range(60)]
    assert not hp._same(hours, rebuilt)



async def test_history_never_borrows_from_registered_foreign_device(hass, monkeypatch):
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    devices, registry = dr.async_get(hass), er.async_get(hass)
    own, foreign = (
        devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", name)})
        for name in ("own", "foreign")
    )
    source = registry.async_get_or_create("sensor", "mqtt", "own_combined", suggested_object_id="own_combined",
                                          config_entry=mqtt, device_id=own.id).entity_id
    mine = registry.async_get_or_create("sensor", "mqtt", "own_r5t", suggested_object_id="own_r5t",
                                        config_entry=mqtt, device_id=own.id).entity_id
    theirs = registry.async_get_or_create("sensor", "mqtt", "foreign_r5t", suggested_object_id="foreign_r5t",
                                          config_entry=mqtt, device_id=foreign.id).entity_id
    for entity in (mine, theirs):
        hass.states.async_set(entity, "40")
    hours = [hp.hourly.Row(T0 + h * 3600, 40, 39, 41) for h in range(hp.PROOF_H)]
    observed = [(row.start + m * 60, 40, tank.OBSERVED) for row in hours for m in range(60)]
    statistics = AsyncMock(return_value=hours)
    monkeypatch.setattr(hp, "_statistics", statistics)
    coordinator = NS(source_entity=source)
    assert await hp._matching_statistics(hass, coordinator, T0, NOW, observed) == hours
    statistics.assert_awaited_once_with(hass, mine, T0, NOW)

    # Even identical historic temperatures on the other installation are no
    # substitute when our own sensor is missing.
    hass.states.async_remove(mine)
    statistics.reset_mock()
    assert await hp._matching_statistics(hass, coordinator, T0, NOW, observed) == []
    statistics.assert_not_awaited()


async def test_history_refuses_unbounded_sensor_candidates(hass, monkeypatch):
    for index in range(hp.MAX_CANDIDATES + 1):
        hass.states.async_set(f"sensor.ambiguous_{index}_r5t", "40")
    statistics = AsyncMock()
    monkeypatch.setattr(hp, "_statistics", statistics)
    assert await hp._matching_statistics(hass, NS(), T0, NOW, []) == []
    statistics.assert_not_awaited()

def test_unregistered_alias_needs_dynamic_agreement_not_just_a_median():
    def series(values):
        return [(T0 + h * 3600 + m * 60, temp, tank.OBSERVED)
                for h, temp in enumerate(values) for m in range(60)]
    def hourly(values):
        return [hp.hourly.Row(T0 + h * 3600, temp, temp - .1, temp + .1)
                for h, temp in enumerate(values)]
    steady = [45.] * 24
    assert not hp._same(hourly(steady), series(steady), require_variation=True)
    pattern = [40. + h % 8 for h in range(24)]
    assert hp._same(hourly(pattern), series(pattern), require_variation=True)
    wrong = pattern[:12] + [v + 6. for v in pattern[12:]]
    assert not hp._same(hourly(wrong), series(pattern), require_variation=True)


@pytest.mark.parametrize("change", ["disabled_before", "disabled_during", "foreign_during"])
async def test_alias_registry_changes_fail_closed(hass, monkeypatch, change):
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    devices, registry = dr.async_get(hass), er.async_get(hass)
    own, foreign = (devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", name)})
                    for name in ("own", "foreign"))
    source = registry.async_get_or_create("sensor", "mqtt", "own_combined",
                                         config_entry=mqtt, device_id=own.id).entity_id
    alias = registry.async_get_or_create("sensor", "mqtt", "own_r5t",
                                        suggested_object_id="own_r5t", config_entry=mqtt, device_id=own.id).entity_id
    hass.states.async_set(alias, "40")
    if change == "disabled_before":
        registry.async_update_entity(alias, disabled_by=er.RegistryEntryDisabler.USER)
        # A stale state can still exist when a registry row has just been disabled.
        hass.states.async_set(alias, "40")
    hours = [hp.hourly.Row(T0 + h * 3600, 40, 39, 41) for h in range(hp.PROOF_H)]
    observed = [(row.start + m * 60, 40, tank.OBSERVED) for row in hours for m in range(60)]
    async def statistics(*_):
        if change == "disabled_during":
            registry.async_update_entity(alias, disabled_by=er.RegistryEntryDisabler.USER)
        elif change == "foreign_during":
            registry.async_update_entity(alias, device_id=foreign.id)
        return hours
    reader = AsyncMock(side_effect=statistics)
    monkeypatch.setattr(hp, "_statistics", reader)
    assert await hp._matching_statistics(hass, NS(source_entity=source), T0, NOW, observed) == []
    assert reader.await_count == (0 if change == "disabled_before" else 1)


@pytest.mark.parametrize("kind", ["own", "foreign", "unbound", "steady", "changed"])
async def test_same_device_conventional_tank_alias(hass, monkeypatch, kind):
    """#1985: recognize the same-device tank template without weakening identity."""
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    devices, registry = dr.async_get(hass), er.async_get(hass)
    own, foreign = (devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", name)})
                    for name in ("own", "foreign"))
    source = registry.async_get_or_create("sensor", "mqtt", "own_combined",
                                         config_entry=mqtt, device_id=own.id).entity_id
    alias = registry.async_get_or_create("sensor", "mqtt", "template_tank_temp",
                                         suggested_object_id="template_tank_temp", config_entry=mqtt,
                                         device_id=None if kind == "unbound" else
                                         foreign.id if kind == "foreign" else own.id).entity_id
    hass.states.async_set(alias, "45")
    values = [45. if kind == "steady" else 40. + h % 8 for h in range(hp.PROOF_H)]
    hours = [hp.hourly.Row(T0 + h * 3600, temp, temp - .1, temp + .1) for h, temp in enumerate(values)]
    observed = [(row.start + m * 60, row.mean, tank.OBSERVED) for row in hours for m in range(60)]
    async def statistics(*_):
        if kind == "changed":
            registry.async_update_entity(alias, device_id=None)
        return hours
    reader = AsyncMock(side_effect=statistics)
    monkeypatch.setattr(hp, "_statistics", reader)
    assert await hp._matching_statistics(hass, NS(source_entity=source), T0, NOW, observed) == (
        hours if kind == "own" else [])
    assert reader.await_count == (0 if kind in ("foreign", "unbound") else 1)


async def test_prefill_upgrade_retries_old_incomplete_receipt(usage, recorder):
    db = usage.coordinator.db
    await db.async_set_model_state(hp.MARKER, {"completed": False, "checked_v2": True,
                                              "retry_after": NOW + hp.EMPTY_RETRY_S})
    assert await usage.prefill.async_run(NOW)
    receipt = await db.async_get_model_state(hp.MARKER)
    assert receipt["completed"] and receipt["checked_v3"] and receipt["hours"] > 1000


@pytest.mark.parametrize("stage", ["later_candidate", "after_read"])
async def test_same_device_alias_proof_fences_later_changes(hass, monkeypatch, stage):
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "own")})
    registry = er.async_get(hass)
    source = registry.async_get_or_create("sensor", "mqtt", "source", config_entry=mqtt, device_id=device.id).entity_id
    aliases = [registry.async_get_or_create("sensor", "mqtt", name, suggested_object_id=name,
                                           config_entry=mqtt, device_id=device.id).entity_id
               for name in ("a_tank_temp", "b_tank_temp")]
    for alias in aliases:
        hass.states.async_set(alias, "45")
    hours = [hp.hourly.Row(T0 + h * 3600, 40 + h % 8, 39 + h % 8, 41 + h % 8) for h in range(hp.PROOF_H)]
    observed = [(row.start + m * 60, row.mean, tank.OBSERVED) for row in hours for m in range(60)]
    def reassign():
        registry.async_update_entity(aliases[0], device_id=None)
    async def statistics(_hass, entity, *_a):
        if entity == aliases[0]:
            return hours
        if stage == "later_candidate":
            reassign()
        return []
    monkeypatch.setattr(hp, "_statistics", statistics)
    proof = []
    result = await hp._matching_statistics(hass, NS(source_entity=source), T0, NOW, observed, proof=proof)
    if stage == "later_candidate":
        assert result == [] and not proof
    else:
        assert result == hours and len(proof) == 1 and proof[0]()
        reassign()
        assert not proof[0]()


async def test_prefill_alias_change_during_insert_rolls_back(usage, hass, recorder, monkeypatch):
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "own")})
    registry = er.async_get(hass)
    source = registry.async_get_or_create("sensor", "mqtt", "mono", suggested_object_id="mono",
                                         config_entry=mqtt, device_id=device.id).entity_id
    alias = registry.async_get_or_create("sensor", "mqtt", "template_tank_temp",
                                        suggested_object_id="template_tank_temp", config_entry=mqtt,
                                        device_id=device.id).entity_id
    usage.coordinator.source_entity = source
    hass.states.async_set(alias, "57")
    hass.states.async_remove(SENSOR)
    db = usage.coordinator.db
    await db.async_set_model_state(ds.BACKFILL_MARKER, {"completed": True, "entity": source, "attribute": True})
    async def points(*_a):
        return [(T0 + m * 60, t) for m, t, _ in DATA["points"] if T0 + m * 60 >= LIVE_FROM]
    monkeypatch.setattr(du, "_recorder_points", points)
    before = await ds.fetch(usage._conn(), 0)
    insert = ds.insert_history
    async def change(path, rows, rebuilt, current, *, owner=None):
        assert rebuilt and current()
        registry.async_update_entity(alias, device_id=None)
        assert not current()
        return await insert(path, rows, rebuilt, current, owner=owner)
    monkeypatch.setattr(ds, "insert_history", change)
    assert not await usage.prefill.async_run(NOW)
    assert await ds.fetch(usage._conn(), 0) == before
    assert not (await db.async_get_model_state(hp.MARKER) or {}).get("completed")
