"""#720: config-entry settings remain authoritative after restoring observations."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import DOMAIN, MODEL_STATE_ADAPTIVE
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot, DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.ml.adaptive_thresholds import AdaptiveThresholds
from custom_components.daikin_cycle_ml.storage.db import CycleDB

SHORT = "short_run_threshold_min"
OFF = "good_off_threshold_min"
TARGET = "target_cycles_per_day"


def _coord(hass, db, minimum, *, enabled=True):
    options = {"adaptive_thresholds_enabled": enabled}
    if minimum is not None:
        options["adaptive_min_samples"] = minimum
    entry = MockConfigEntry(domain=DOMAIN, options=options)
    entry.add_to_hass(hass)
    coord = DaikinCycleMLCoordinator(hass, entry)
    coord.db = db
    coord.data = DataSnapshot(mode="heating")
    return coord


def _history(minimum, *, run_seconds=720):
    learner = AdaptiveThresholds(min_samples=minimum)
    for _ in range(24):
        learner.observe_cycle("heating", run_seconds, 360)
    learner.observe_cycle("dhw", 1500, 1200)
    for _ in range(8):
        learner.observe_day(5)
    return learner.to_dict()


@pytest.mark.parametrize(("saved_minimum", "minimum", "ready"), [
    (20, 40, False), (40, 20, True), (20, 20, True),
])
async def test_reload_uses_current_config_and_preserves_every_observation(hass, tmp_path, saved_minimum, minimum, ready):
    path = str(tmp_path / "adaptive.db")
    db = CycleDB(path)
    await db.async_open()
    history = _history(saved_minimum)
    try:
        await db.async_initialize()
        await db.async_set_model_state(MODEL_STATE_ADAPTIVE, history)
    finally:
        await db.async_close()

    reopened = CycleDB(path)
    await reopened.async_open()
    try:
        c = _coord(hass, reopened, minimum)
        assert c.adaptive.min_samples == minimum
        assert await c.async_load_adaptive_state()
        assert c.adaptive.to_dict() == {**history, "min_samples": minimum}
        assert c.adaptive.learn_short_run_min("heating") == (12 if ready else None)
        assert c._effective_threshold(SHORT, 20) == (12 if ready else 20)
        assert c._effective_threshold(OFF, 15) == (6 if ready else 15)
        assert c._effective_threshold(TARGET, 9) == (5 if ready else 9)

        # Save again, then create the fresh coordinator that an options reload
        # would construct. Persisted observations survive another policy change.
        assert await c.async_save_adaptive_state()
        policy = 45 if ready else 15
        next_coord = _coord(hass, reopened, policy)
        assert await next_coord.async_load_adaptive_state()
        assert next_coord.adaptive.to_dict() == {**history, "min_samples": policy}
        assert next_coord._effective_threshold(SHORT, 20) == (20 if ready else 12)
    finally:
        await reopened.async_close()


async def test_legacy_history_disabled_missing_and_invalid_state(hass):
    db = CycleDB(":memory:")
    await db.async_open()
    try:
        await db.async_initialize()
        c = _coord(hass, db, 20)
        initial = c.adaptive
        assert not await c.async_load_adaptive_state()
        assert c.adaptive is initial and c._effective_threshold(SHORT, 20) == 20
        await db.async_set_model_state(MODEL_STATE_ADAPTIVE, {"run_min": {"heating": ["invalid"]}})
        assert not await c.async_load_adaptive_state()
        assert c.adaptive is initial and c._effective_threshold(SHORT, 20) == 20

        legacy = _history(40, run_seconds=120)
        legacy.pop("min_samples")
        await db.async_set_model_state(MODEL_STATE_ADAPTIVE, legacy)
        assert await c.async_load_adaptive_state()
        assert c.adaptive.learn_short_run_min("heating") == 2
        assert c._effective_threshold(SHORT, 20) == 10  # #408 safety floor
        legacy_coord = _coord(hass, db, 40)
        assert await legacy_coord.async_load_adaptive_state()
        assert legacy_coord.adaptive.to_dict() == {**legacy, "min_samples": 40}
        assert legacy_coord._effective_threshold(SHORT, 20) == 20

        # A malformed former policy doesn't spoil valid observations, and
        # without an explicit option the current default applies.
        await db.async_set_model_state(MODEL_STATE_ADAPTIVE, {**legacy, "min_samples": "obsolete"})
        disabled = _coord(hass, db, None, enabled=False)
        assert await disabled.async_load_adaptive_state()
        assert disabled.adaptive.to_dict() == {**legacy, "min_samples": 20}
        assert disabled.adaptive.learn_short_run_min("heating") == 2
        assert disabled._effective_threshold(SHORT, 20) == 20
    finally:
        await db.async_close()


async def test_close_waits_for_sqlite_worker_without_blocking_ha():
    import asyncio
    import threading
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    db = CycleDB(":memory:")
    for _ in range(10):
        await db.async_open()
        worker = getattr(db._conn, "_thread", db._conn)
        await db.async_close()
        assert not worker.is_alive()
        await db.async_close()

    stop = threading.Event()
    started = asyncio.Event()
    worker = threading.Thread(target=stop.wait, args=(5,))
    worker.start()
    db._conn = SimpleNamespace(close=AsyncMock(side_effect=started.set), _thread=worker)
    closing = asyncio.create_task(db.async_close())
    try:
        await started.wait()
        assert worker.is_alive() and not closing.done()
    finally:
        stop.set()
        await closing
    assert not worker.is_alive()

    # Future connection implementations may not expose a worker.
    db._conn = SimpleNamespace(close=AsyncMock())
    await db.async_close()
    assert db._conn is None
