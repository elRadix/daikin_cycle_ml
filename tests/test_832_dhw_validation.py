"""Temperature-only DHW validation keeps predictions separate from outcomes."""
from types import SimpleNamespace
from unittest.mock import Mock

from custom_components.daikin_cycle_ml import dhw_usage
from custom_components.daikin_cycle_ml.engine import dhw_validation as evidence
from custom_components.daikin_cycle_ml.storage import dhw_samples
from custom_components.daikin_cycle_ml.storage.db import CycleDB

T0 = 360000


def _advance(state, now, report, *, source="same", temp=48.0, loss=0.4):
    return evidence.advance(state, now=now, temp=temp, observed_at=report, source=source, loss_kph=loss)


def test_late_stale_and_switched_source_abstain_without_erasing_evidence():
    initial = _advance({}, T0, T0)
    assert initial["pending"]["predicted_c"] == 47.8
    due = T0 + evidence.HORIZON_S
    assert _advance(initial, due, T0) == initial
    assert _advance(initial, due, due - 1) == initial  # before forecast horizon
    for changed in (
        _advance(initial, due + evidence.MATCH_S + 1, None),
        _advance(initial, due, due, source="another", loss=None),
    ):
        assert changed["unpaired"] == 1
        assert "rows" not in changed and "pending" not in changed
    for temp, loss in ((None, 0.4), (float("nan"), 0.4), (48, None), (48, 3.0)):
        assert _advance({}, T0, T0, temp=temp, loss=loss) == {}


def test_standing_loss_horizon_uses_observation_time():
    issued = T0 + 60
    due = T0 + evidence.HORIZON_S
    initial = _advance({}, issued, T0)
    evaluated = _advance(initial, due + 60, due, temp=46.1, loss=None)
    row = evaluated["rows"][0]
    assert row["issued"] == issued
    assert row["due"] == due
    assert row["observed_at"] == due
    assert evidence.summarize(evaluated)["matched_temperature_pairs"] == 1


def test_fresh_endpoint_is_matched_before_expiring_the_standing_loss_pair():
    due = T0 + evidence.HORIZON_S
    initial = _advance({}, T0, T0)
    end_observed_at = due + evidence.MATCH_S
    evaluated = _advance(initial, end_observed_at + 60, end_observed_at, temp=46.1, loss=None)
    assert evaluated["rows"][0]["observed_at"] == end_observed_at
    assert "unpaired" not in evaluated
    rejected = _advance(initial, end_observed_at + 60, end_observed_at + 1, loss=None)
    assert rejected["unpaired"] == 1 and "rows" not in rejected


def test_evidence_keeps_a_bounded_window():
    stored = {"rows": [{"old": i} for i in range(evidence.KEEP_ROWS)]}
    pending = _advance(stored, T0, T0)
    due = T0 + evidence.HORIZON_S
    evaluated = _advance(pending, due, due, loss=None)
    assert len(evaluated["rows"]) == evidence.KEEP_ROWS
    assert evaluated["rows"][0]["old"] == 1
    assert evaluated["rows"][-1]["observed_c"] == 48
    assert _advance(evaluated, due + 60, due, loss=None) == evaluated


async def test_live_tank_sample_persists_reference_and_matches_after_reload(tmp_path, monkeypatch):
    db = CycleDB(tmp_path / "tank.db")
    await db.async_open()
    try:
        await db.async_initialize()
        await dhw_samples.migrate_v36(db._require())
        c = SimpleNamespace(db=db, data=SimpleNamespace(source_entity_ids=("sensor.synthetic_tank",)),
                            dhw_usage={"standing_loss_k_per_h": 0.4})
        monkeypatch.setattr(dhw_usage, "sample_of", lambda _s, *, absent_heaters=frozenset(): (48.0, 0))
        owner = dhw_usage.DhwUsage(None, c)
        owner.refresh = Mock()
        owner._tank_observation = Mock(return_value=(48.0, T0, "sensor.synthetic_tank"))
        assert await owner.async_sample(T0)
        first = await db.async_get_model_state(evidence.KEY)
        assert not first.get("rows") and first["pending"]["predicted_c"] == 47.8

        reopened = dhw_usage.DhwUsage(None, c)
        reopened.refresh = Mock()
        due = T0 + evidence.HORIZON_S
        reopened._tank_observation = Mock(return_value=(46.1, due, "sensor.synthetic_tank"))
        assert await reopened.async_sample(due)
        row = (await db.async_get_model_state(evidence.KEY))["rows"][0]
        assert row == {"issued": T0, "due": due, "initial_observed_at": T0, "initial_c": 48.0,
                       "predicted_c": 47.8, "model": "standing_loss_only", "observed_at": due,
                       "observed_c": 46.1}
    finally:
        await db.async_close()


async def test_validation_storage_failure_does_not_make_tank_sampling_fail(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    db = CycleDB(tmp_path / "failure.db")
    await db.async_open()
    try:
        await db.async_initialize()
        await dhw_samples.migrate_v36(db._require())
        c = SimpleNamespace(db=db, data=SimpleNamespace(),
                            dhw_usage={"standing_loss_k_per_h": 0.4})
        monkeypatch.setattr(dhw_usage, "sample_of", lambda _s, *, absent_heaters=frozenset(): (48.0, 0))
        owner = dhw_usage.DhwUsage(None, c)
        owner.refresh = Mock()
        owner._tank_observation = Mock(return_value=(None, None, None))
        monkeypatch.setattr(db, "async_get_model_state", AsyncMock(side_effect=OSError("test")))
        assert await owner.async_sample(T0)
        assert len(await dhw_samples.fetch(db._require(), T0)) == 1
        assert owner._validation_state is None
    finally:
        await db.async_close()
