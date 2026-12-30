"""Minimal reporting-only reproduction of #1921 move-log loss.

The move tuple stands for the verified native schedule move, not measured
heat or saved power. The chosen earlier start has already passed.
"""

from datetime import UTC, datetime

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_move_log as ml
from homeassistant.const import EVENT_CALL_SERVICE
from tests import test_574_blueprints as blueprint
from tests.test_574_blueprint_support import _setup
from tests.test_588_card_setup import real_reload  # noqa:F401

BASE = 1_000_000.0
BEST = BASE + 600
USUAL = BASE + 7200


def compare(usual=USUAL, best=BEST, kwh=2.4, solar=1.2):
    return {
        "usual_ts": usual,
        "best_ts": best,
        "starts": [
            {"ts": usual, "kwh": 3.0, "solar_kwh": 0.0},
            {"ts": best, "kwh": kwh, "solar_kwh": solar},
        ],
    }


def recorded():
    before = ml.update({}, compare(), None, BASE)
    return ml.update(before, None, (BEST, USUAL), BEST)


def test_recorded_earlier_move_keeps_receipt_after_later_forecast():
    old = recorded()
    updated = ml.update(old, compare(USUAL + 86400, BEST + 86400), None, BEST + 300)
    # Forecasting tomorrow is not a cancellation receipt for the earlier
    # already-started move; the forecast is not measured saving.
    assert updated[str(round(USUAL))] == old[str(round(USUAL))]
    assert ml.summary(updated, USUAL + 1)["gained"]["runs"] == 1


def test_recorded_move_does_not_turn_missed_after_clock_correction():
    old = recorded()
    updated = ml.update(old, compare(kwh=2.5, solar=1.1), None, BEST - 300)
    assert updated[str(round(USUAL))] == old[str(round(USUAL))]
    assert ml.summary(updated, USUAL + 1)["missed"]["runs"] == 0


def test_abandoned_unconfirmed_future_forecast_is_removed():
    old = ml.update({}, compare(), None, BASE)
    assert (
        ml.update(old, compare(USUAL + 86400, BEST + 86400), None, BASE + 300).get(
            str(round(USUAL))
        )
        is None
    )


def test_forward_normal_move_remains_until_window_expiry():
    old = recorded()
    after = ml.update(old, compare(USUAL + 86400, BEST + 86400), None, USUAL + 1)
    assert after[str(round(USUAL))] == old[str(round(USUAL))]
    assert ml.summary(after, USUAL + 1)["gained"] == {"runs": 1, "kwh": 0.6, "solar_kwh": 1.2}
    assert ml.update(after, None, None, USUAL + 32 * 86400) == {}


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("rollback", [False, True])
async def test_real_entry_preserves_move_receipt_after_reload(hass, freezer, rollback, tmp_path):
    """The persisted schedule receipt survives a real HA reload and replan."""
    hass.config.config_dir = str(tmp_path)
    now = datetime(2026, 12, 29, 8, tzinfo=UTC)
    freezer.move_to(now)
    actions = []

    def on_call(event):
        if event.data.get("domain") in {
            "climate",
            "switch",
            "number",
            "select",
            "button",
            "water_heater",
            "mqtt",
            "daikin_onecta",
            "automation",
            "script",
            "homeassistant",
        }:
            actions.append(event.data["domain"])

    unsub = hass.bus.async_listen(EVENT_CALL_SERVICE, on_call)
    entry = await _setup(hass)
    start = now.timestamp()
    best, usual = start + 600, start + 7200
    key = str(round(usual))
    try:
        coord = entry.runtime_data
        tank = coord.dhw_tank
        await tank._log_move({"compare": compare(usual, best)}, start)
        freezer.move_to(datetime.fromtimestamp(best, UTC))
        # Supply synthetic confirmed schedule receipt at its persistence
        # boundary; no equipment operation or measured savings implied.
        tank.moved = (best, usual)
        await tank._log_move({"compare": None}, best)
        original = (await coord.db.async_get_model_state(ml.KEY))[key]
        assert original["moved"] is True
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        recovered = entry.runtime_data
        assert recovered is not coord
        tank = recovered.dhw_tank
        assert tank.moved is None
        assert (await recovered.db.async_get_model_state(ml.KEY))[key] == original
        if rollback:
            at, revised = best - 300, compare(usual, best, kwh=2.5, solar=1.1)
        else:
            at, revised = best + 300, compare(usual + 86400, best + 86400)
        freezer.move_to(datetime.fromtimestamp(at, UTC))
        await tank._log_move({"compare": revised}, at)
        freezer.move_to(datetime.fromtimestamp(usual + 1, UTC))
        summary = await tank._log_move({"compare": None}, usual + 1)
        assert (await recovered.db.async_get_model_state(ml.KEY))[key] == original
        assert summary["gained"] == {"runs": 1, "kwh": 0.6, "solar_kwh": 1.2}
        assert summary["missed"]["runs"] == 0
        assert actions == []
    finally:
        unsub()
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
