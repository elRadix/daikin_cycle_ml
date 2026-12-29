"""Offline baseline witnesses for malformed persisted/provided data."""
import math

import pytest

from custom_components.daikin_cycle_ml.emhass_history import History
from custom_components.daikin_cycle_ml.engine import day_forecast as df
from custom_components.daikin_cycle_ml.engine import model_datasheets as md
from custom_components.daikin_cycle_ml.engine.cycle_detector import CycleDetector
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_877_emhass_bridge import T, clock


def test_forecast_hour_restore_ignores_nondecimal_unicode_key():
    good = {"out_sum": 15., "out_s": 1., "el": 1., "th": 2.}
    assert df.restore_hours({"7": good, "²": good, "9" * 5000: good,
                             "24": good, "8": "bad"}) == {"7": good}
    assert df.restore_hours({"07": {**good, "el": 0.}, "8": {**good, "out_sum": None},
                             "9": {**good, "th": False}}) == {"7": {**good, "el": 0.}}


async def test_forecast_hour_restore_ignores_unrepresentable_number(tmp_path):
    good = {"out_sum": 15., "out_s": 1., "el": 1., "th": 2.}
    db = CycleDB(tmp_path / "forecast.db")
    await db.async_initialize()
    try:
        await db.async_set_model_state("forecast_hours", {"7": good, "8": {**good, "out_sum": 10**400}})
        assert df.restore_hours(await db.async_get_model_state("forecast_hours")) == {"7": good}
    finally:
        await db.async_close()


@pytest.mark.parametrize("bad", [None, [], "bad"])
async def test_datasheet_corrupt_per_model_shape_preserves_valid_override(hass, bad):
    store = md._store(hass, "entry")
    good = {"family": "test", "kw": 6., "nom_cop": 4., "lwt_min": 25., "lwt_max": 50.}
    await store.async_save({"version": 1, "models": {"good": good}})
    assert await md.load_user(hass, "entry") == {"good": good}
    await store.async_save({"version": 1, "models": {"good": good, "bad": bad}})
    assert md.merge({}, await md.load_user(hass, "entry")) == {"good": {**good, "source": "user"}}
    # Avoid discarding any valid override, and don't overwrite the corrupt file.
    assert (await store.async_load())["models"] == {"good": good, "bad": bad}
    await store.async_save({"version": 1, "models": {"bad": bad}})
    # The coordinator's explicit fallback catches only UserDatasheetError.
    with pytest.raises(md.UserDatasheetError):
        await md.load_user(hass, "entry")


@pytest.mark.parametrize("bad", [10**400, float("inf"), float("nan")])
async def test_restored_detector_sample_ignores_invalid_numbers(bad, tmp_path):
    snapshot = {"state": "running", "start_ts": 1000., "last_seen_ts": 1100.,
                "rps_samples": [20., bad], "dt_samples": [3.], "outdoor_samples": [5.]}
    detector = CycleDetector()
    db = CycleDB(tmp_path / "detector.db")
    await db.async_initialize()
    try:
        await db.async_set_model_state("detector_state", snapshot)
        detector.restore_from_dict(await db.async_get_model_state("detector_state"), now=1110.)
    finally:
        await db.async_close()
    assert detector.state == "running"
    assert detector.to_dict()["rps_samples"] == [20.]
    assert math.isfinite(detector.to_dict()["rps_samples"][0])


def test_restored_detector_invalid_timestamp_is_ignored_before_state_change():
    detector = CycleDetector()
    detector.restore_from_dict({"state": "running", "start_ts": 1000., "last_seen_ts": 10**400}, now=1110.)
    assert detector.state == "idle"
    assert not detector.to_dict()


async def test_emhass_future_persisted_history_does_not_evict_valid_recent_history(hass, freezer):
    clock(freezer, T + 3600)
    history = History(hass, "entry", "A", 1800)
    await history.store.async_save({"revision": "A", "rows": {
        str(T): [0.5, True], str(T + 365 * 86400): [1.0, True], "-1800": [1.0, True],
    }})
    await history.load()
    history.add(T + 1800, 0.8, True)
    assert history.rows == {T: (0.5, True), T + 1800: (0.8, True)}
