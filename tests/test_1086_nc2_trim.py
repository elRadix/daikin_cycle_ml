"""NC2 simulated weather-dependent Comfort Trim with the real mock journal."""
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.engine.native_trim_advice import offset_advice
from custom_components.daikin_cycle_ml.engine.native_trim_preferences import preview_trim
from homeassistant.const import EVENT_CALL_SERVICE
from tests.native_mock_journal import RestorePhase
from tests.native_trim_replay import installation, replay


@pytest.mark.parametrize("mode", ["ask", "act"])
@pytest.mark.parametrize("cut", ["exact", "lost", "expired", "expired_return", "manual", "legacy", "sibling", "reserve", "off", "pause", "stale",
                                 "incomplete", "backtest", "early", "unscored", "defrost", "contrary", "takeover", "spent", "unrestored"])
async def test_offset_cycle(hass, tmp_path, mode, cut):
    services = []
    stop = hass.bus.async_listen(EVENT_CALL_SERVICE, services.append)
    try:
        calls, state = await replay(hass, tmp_path, mode, cut)
        assert not services
        if cut in ("exact", "lost"):
            assert calls == 2 and not state.in_flight
            (row,) = state.rows
            assert row.restore.phase is RestorePhase.RELEASED
            assert row.action.wanted.magnitude == -1 and row.restore.released_reading.value.magnitude == -2
        elif cut == "unrestored":
            assert calls == 2 and state.in_flight
        elif cut in ("contrary", "takeover", "spent", "expired_return"):
            assert calls == 1 and state.in_flight
        else:
            assert not calls
    finally:
        stop()


def test_advice_boundaries():
    installed, selection, sample = installation("ask")
    plan = preview_trim((installed,), selection)
    now = sample.observed
    assert offset_advice(plan, sample, now).magnitude == -1
    assert offset_advice(plan, replace(sample, room_c=22), now).magnitude == -3
    for changes in ({"changed": now}, {"defrost": True}, {"dhw": True}, {"learning": True},
                    {"room_c": float("nan")}, {"steady_heating": False}, {"room_c": 21.3},
                    {"water_c": 50}, {"reverse_blocked": True}, {"offset": replace(sample.offset, magnitude=3)},
                    {"binding": replace(sample.binding, source_revision=2)}):
        assert offset_advice(plan, replace(sample, **changes), now) is None
    assert offset_advice(plan, sample, replace(now, seconds=now.seconds + 121)) is None


@pytest.mark.parametrize("room,water,defrost", [(20, 32, False), (22, 32, False), (21, 32, False),
                                             (20, 50, False), (20, 32, True)])
async def test_offset_parity_with_installed_yaml(hass, tmp_path, freezer, room, water, defrost):
    from tests import test_574_blueprints as blueprint

    installed, selection, sample = installation("advise")
    sample = replace(sample, room_c=room, water_c=water, defrost=defrost, steady_heating=not defrost)
    candidate = offset_advice(preview_trim((installed,), selection), sample, sample.observed)
    freezer.move_to("2026-12-10 09:01:15")
    hass.states.async_set(selection.target, "-2")
    freezer.tick(14400)
    attrs = blueprint._automation_attrs(automation={"room_c": room, "lw_setpoint_c": water,
                                                    "defrost": defrost, "safe_to_adjust": not defrost})
    calls = await blueprint._setup(hass, tmp_path, blueprint.TRIM, dict(installed.inputs), attrs)
    try:
        await blueprint._run(hass)
        advice = [c.data.get("action") for c in calls["daikin_cycle_ml.report_action"]
                  if c.data.get("kind") == "advice" and c.data.get("action")]
        assert advice == ([f"Water offset -2 → {candidate.magnitude:g} K"] if candidate else [])
        assert not calls["number.set_value"] and not calls["climate.set_temperature"]
    finally:
        await blueprint._stop(hass)
