"""Private lab-only chronology, source epoch and configuration witness."""

import datetime as dt
import sqlite3
import time

import pytest

from custom_components.daikin_cycle_ml import _cancel_coordinator_timers
from custom_components.daikin_cycle_ml.const import MODEL_STATE_ADAPTIVE
from custom_components.daikin_cycle_ml.dhw_forecast_evidence import ForecastEvidence
from custom_components.daikin_cycle_ml.engine import dhw_forecast_evidence as e
from custom_components.daikin_cycle_ml.engine import dhw_learning as learning
from custom_components.daikin_cycle_ml.ml.adaptive_thresholds import AdaptiveThresholds
from custom_components.daikin_cycle_ml.ml.healthy_reference import (
    SLOT_S,
    HealthyReference,
    Observation,
)
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from tests.test_443_ml_v2_wiring import _coord
from tests.test_443_ml_v2_wiring import db as db
from tests.test_574_blueprint_support import _setup
from tests.test_651_dhw_profile import _day
from tests.test_dhw_prospective_evidence import DAY, stamp


async def test_new_tank_probe_does_not_inherit_training_from_old_probe_after_restart(
    hass, monkeypatch, freezer
):
    await hass.config.async_set_time_zone("UTC")
    # We drive the actual learner explicitly; prevent accelerated frozen
    # calendar jumps from launching unrelated minute sampling concurrently.
    from custom_components.daikin_cycle_ml import dhw_usage

    monkeypatch.setattr(dhw_usage, "async_track_time_interval", lambda *a, **k: lambda: None)
    now = stamp(DAY, 12)
    freezer.move_to(dt.datetime.fromtimestamp(now, dt.UTC))
    entry = await _setup(hass, options={"energy_tank": 230})
    c = entry.runtime_data
    # The jumps below also reach 03:00: nightly maintenance would still use the database while the test closes it.
    _cancel_coordinator_timers(c)
    tank = c.dhw_tank
    source = "sensor.old_tank"
    original_observation = tank._tank_observation

    def bound_observation():
        temp, ts, _ = original_observation()
        return temp, ts, source

    monkeypatch.setattr(tank, "_tank_observation", bound_observation)
    # Model an established installation's persisted binding; setup fixture's
    # temporary default probe is not part of this test's deployment.
    initial_fingerprint = tank._forecast_source(source)
    await c.db.async_set_model_state(
        e.KEY, {**e.restore(None), "source": initial_fingerprint, "generation": 1}
    )
    tank.forecast_evidence = ForecastEvidence(time.time)
    midnight = stamp(DAY, 0)
    samples = [
        (ts, temp, f | learning.tank.OBSERVED)
        for i in range(28, 0, -1)
        for ts, temp, f in _day(midnight - i * 86400, [(7.0, 4.0), (19.0, 3.0)])
    ]
    await ds.insert(tank._conn(), samples)
    await tank.async_learn(now)
    initial = await c.db.async_get_model_state(e.KEY)
    assert len(initial["rows"]) == 1 and initial["rows"][0]["status"] == "pending"
    assert tank.learner.report["days"] >= 7
    # Same equipment binding on restart retains legitimate evidence.
    tank.forecast_evidence = ForecastEvidence(time.time)
    tank.learner = learning.Learner()
    await tank.async_learn(now)
    assert await c.db.async_get_model_state(e.KEY) == initial
    # Actual configured probe change. Existing historical rows remain; no new
    # sensor sample whatsoever after this time. New generation must not borrow.
    source = "sensor.replacement_tank"
    freezer.move_to(dt.datetime.fromtimestamp(now + 86400, dt.UTC))
    await hass.async_block_till_done()
    original_save = c.db.async_set_model_state

    async def fail_binding(key, value):
        if key == e.KEY:
            raise sqlite3.OperationalError("binding checkpoint unavailable")
        await original_save(key, value)

    monkeypatch.setattr(c.db, "async_set_model_state", fail_binding)
    # The real observed source must not enter the untagged history until
    # the new epoch is durably stored and survives a restart.
    before_samples = await ds.fetch(tank._conn(), now)
    with pytest.raises(ds.SampleBusy, match="not durably bound"):
        await tank.async_sample(now + 86400)
    assert await ds.fetch(tank._conn(), now) == before_samples
    assert await tank.async_learn(now + 86400) == {}
    assert not tank.learner.report
    assert await c.db.async_get_model_state(e.KEY) == initial
    monkeypatch.setattr(c.db, "async_set_model_state", original_save)
    tank.forecast_evidence = ForecastEvidence(time.time)
    await tank.async_learn(now + 86400)
    changed = await c.db.async_get_model_state(e.KEY)
    assert changed["source"] != initial["source"] and changed["generation"] > initial["generation"]
    assert changed["rows"][0]["status"] == "source_changed"
    assert not any(
        row["generation"] == changed["generation"] and row["status"] == "pending"
        for row in changed["rows"]
    )
    assert tank.learner.report["days"] == 0 and not tank.learner.report["adaptive"]
    # Restart: same source generation and no newly observed day. Cannot resurrect old data.
    tank.forecast_evidence = ForecastEvidence(time.time)
    tank.learner = learning.Learner()
    freezer.move_to(dt.datetime.fromtimestamp(now + 2 * 86400, dt.UTC))
    await hass.async_block_till_done()
    await tank.async_learn(now + 2 * 86400)
    assert tank.learner.report["days"] == 0
    assert not any(
        row["generation"] == changed["generation"] and row["status"] == "pending"
        for row in (await c.db.async_get_model_state(e.KEY))["rows"]
    )
    assert await ds.fetch(tank._conn(), midnight - 28 * 86400, until=midnight - 1) == samples
    # Recovery: seven complete days of new observations collected after the source transition.
    after = midnight + 2 * 86400
    newer = [
        (ts, temp, f | learning.tank.OBSERVED)
        for i in range(10)
        for ts, temp, f in _day(after + i * 86400, [(8.0, 2.0), (20.0, 2.0)])
    ]
    await ds.insert(tank._conn(), newer)
    later = after + 10 * 86400 + 12 * 3600
    freezer.move_to(dt.datetime.fromtimestamp(later, dt.UTC))
    await hass.async_block_till_done()
    await tank.async_learn(later)
    assert 7 <= tank.learner.report["days"] <= 10
    assert any(
        r["generation"] == changed["generation"] and r["status"] == "pending"
        for r in (await c.db.async_get_model_state(e.KEY))["rows"]
    )


async def test_config_min_support_change_survives_adaptive_restore(db):
    old = AdaptiveThresholds(min_samples=3)
    for i in range(8):
        old.observe_cycle("heating", 1800)
    await db.async_set_model_state(MODEL_STATE_ADAPTIVE, old.to_dict())
    c = _coord(db)
    c.options["adaptive_min_samples"] = 12
    assert await c.async_load_adaptive_state()
    assert c.adaptive.min_samples == 12 and c.adaptive.total_samples() == 8
    assert c.adaptive.learn_short_run_min("heating") is None
    c.options["adaptive_min_samples"] = 4
    assert await c.async_load_adaptive_state()
    assert c.adaptive.learn_short_run_min("heating") == 30


def test_healthy_reference_configuration_and_out_of_support():
    ref = HealthyReference("heating", "old")

    def obs(i, out=2.0):
        return Observation(1767225600 + i * SLOT_S, "heating", out, 34.0, 0.5, 5.0, 0.97, 1.0)

    for i in range(12):
        o = obs(i)
        assert ref.commission(o, as_of=o.ts, known_healthy=True).reason == "commissioned"
    assert ref.seal(evidence_available_at=obs(11).ts)
    raw = ref.to_state()
    assert HealthyReference.from_state(raw, mode="heating", epoch="new") is None
    assert HealthyReference.from_state(raw, mode="dhw", epoch="old") is None
    model = HealthyReference.from_state(raw, mode="heating", epoch="old")
    o = obs(12, 18.0)
    assert model.assess(o, as_of=o.ts).reason == "no_reference"
    assert model.assess(obs(13), as_of=obs(13).ts).reason == "scored"


def test_source_outage_does_not_discard_same_probe_training_window():
    source_a = "a" * 64
    source_b = "b" * 64
    state = e.restore(None)
    initial = stamp(DAY, 12)
    from tests.test_dhw_prospective_evidence import report

    state = e.update(
        state, now=initial, zone=dt.UTC, source=source_a, report=report(), observations={}
    )
    off = e.observe(state, None, initial + 60)
    off = e.restore(off)
    resumed = e.observe(off, source_a, initial + 120)
    assert resumed.get("source_since") is None
    changed = e.observe(resumed, source_b, initial + 180)
    assert changed["source_since"] == initial + 180
    assert e.restore(changed) == changed
    again = e.observe(e.observe(changed, None, initial + 240), source_b, initial + 300)
    assert again["source_since"] == initial + 180


async def test_training_binding_is_durable_before_first_forecast(db):
    first = ForecastEvidence()
    now = stamp(DAY, 12)
    a = "a" * 64
    b = "b" * 64
    assert await first.record(db, a, now, dt.UTC, establish_training=True)
    state = await db.async_get_model_state(e.KEY)
    assert state["training_source"] == a and not state["rows"]
    second = ForecastEvidence()
    # The durable binding remains intact, but an unresolved startup route
    # cannot authorize learning or evidence publication.
    assert not await second.record(db, None, now + 60, dt.UTC)
    assert second.startup_unresolved and second.summary() == {}
    assert await db.async_get_model_state(e.KEY) == state
    assert await second.record(db, a, now + 120, dt.UTC)
    assert not second.startup_unresolved
    assert await db.async_get_model_state(e.KEY) == state
    assert second.state["training_source"] == a and "source_since" not in second.state
    assert await second.record(db, b, now + 180, dt.UTC, establish_training=True)
    assert second.state["training_source"] == b and second.state["source_since"] == now + 180
    assert e.restore(await db.async_get_model_state(e.KEY)) == second.state

@pytest.mark.parametrize(("key", "invalid"), [
    ("source_since", float("nan")),
    ("source_since", -1.0),
    ("training_source", "invalid"),
    ("training_source", 7),
])
def test_bad_training_binding_metadata_rejected(key, invalid):
    a = "a" * 64
    bound = e.observe(e.restore(None), a, stamp(DAY,12), establish_training=True)
    assert e.restore(bound) == bound
    assert e.restore({**bound, key: invalid}) == e.restore(None)


def test_auto_source_volume_and_zone_changes_keep_the_learned_history(monkeypatch):
    """The same probe keeps weeks of temperatures: only the forecast proof starts again."""
    from types import SimpleNamespace as NS

    from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage

    coordinator = NS(source_entity="sensor.composite", individual_prefix="esp", _source_resolution={"mode": "auto"}, options={})
    tank = DhwUsage.__new__(DhwUsage)
    tank.coordinator = coordinator
    state, now = e.restore(None), stamp(DAY, 12)

    def see(entity, chosen, litres=230):
        nonlocal state, now
        coordinator._source_resolution["chosen"], coordinator.options["energy_tank"], now = chosen, litres, now + 30
        state = e.restore(e.observe(state, tank._forecast_source(entity), now, establish_training=True, probe=tank._probe(entity)))
        return state["generation"], state.get("source_since")

    assert see("sensor.esp_r5t", "individual") == (1, None)
    assert see("sensor.composite", "monolithic") == (2, None)
    assert see(None, "individual") == (3, None)
    assert see("sensor.esp_r5t", "individual") == (4, None)
    assert see("sensor.esp_r5t", "individual", 180) == (5, None)
    coordinator._source_resolution["mode"] = "individual"
    assert see("sensor.esp_r5t", "individual")[1] == now            # another way of reading: a new start
    assert see("sensor.other_tank", "individual")[1] == now


def test_history_from_before_the_probe_was_stored_is_kept():
    a, b = "a" * 64, "b" * 64
    old = {**e.restore(None), "source": a, "generation": 1}
    assert "source_since" not in e.observe(old, b, stamp(DAY, 12), establish_training=True, probe=e.probe_id("sensor.tank"))
