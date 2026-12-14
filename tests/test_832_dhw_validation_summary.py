"""Aggregate DHW validation distinguishes temperature evidence from missing labels."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage, diagnostics
from custom_components.daikin_cycle_ml.storage import dhw_samples
from custom_components.daikin_cycle_ml.storage.db import CycleDB

from custom_components.daikin_cycle_ml.engine import dhw_validation as validation


def test_temperature_summary_compares_only_same_complete_pairs():
    state = {"pending": {"source": "not exported", "due": 90}, "unpaired": 5, "rows": [
        {"initial_c": 48, "predicted_c": 47.8, "observed_c": 47.5, "observed_at": 100},
        {"initial_c": 42, "predicted_c": 41.8, "observed_c": 40.3, "observed_at": 200},
        {"initial_c": 49, "predicted_c": 48.8, "observed_c": None},
        {"initial_c": 44, "predicted_c": float("inf"), "observed_c": 42},
        "non-row",
        {"initial_c": True, "predicted_c": 42, "observed_c": 43},
    ]}
    got = validation.summarize(state)
    assert got["matched_temperature_pairs"] == 2 and got["unpaired_attempts_total"] == 5
    assert got["pending_temperature_pair"] and got["status"] == "temperature_pairs_available"
    assert got["reference_mae_c"] == pytest.approx(.90)
    assert got["persistence_mae_c"] == pytest.approx(1.10)
    assert got["scope"] == "tank_temperature_only"
    assert got["unscored"] == ["draw_demand", "delivered_heat", "schedule_execution", "cost"]
    assert "observed_at" not in repr(got) and "not exported" not in repr(got)


def test_empty_summary_abstains_instead_of_reporting_zero_error():
    empty = validation.summarize({"unpaired": "invalid"})
    assert empty["unpaired_attempts_total"] == 0
    assert empty["status"] == "no_temperature_pairs" and not empty["pending_temperature_pair"]
    assert empty["reference_mae_c"] is None and empty["persistence_mae_c"] is None


async def test_real_dhw_diagnostics_read_aggregate_after_restart_without_changing_ledger(tmp_path, monkeypatch):
    db = CycleDB(tmp_path / "summary.db")
    await db.async_open()
    try:
        await db.async_initialize()
        await dhw_samples.migrate_v36(db._require())
        c = SimpleNamespace(db=db)
        c.dhw_tank = DhwUsage(None, c)
        empty = (await diagnostics(c))["temperature_validation"]
        assert empty["status"] == "no_temperature_pairs"
        state = {"rows": [{"initial_c": 48, "predicted_c": 47.8, "observed_c": 47.5, "issued": 10}]}
        await db.async_set_model_state(validation.KEY, state)
        out = (await diagnostics(c))["temperature_validation"]
        assert out["matched_temperature_pairs"] == 1 and out["reference_mae_c"] == .3
        assert out["persistence_mae_c"] == .5 and "issued" not in repr(out)
        assert await db.async_get_model_state(validation.KEY) == state
        monkeypatch.setattr(db, "async_get_model_state", AsyncMock(side_effect=OSError))
        assert await c.dhw_tank.validation_summary() == {"status": "storage_unavailable"}
        del c.db
        assert await c.dhw_tank.validation_summary() == {"status": "storage_unavailable"}
    finally:
        await db.async_close()
