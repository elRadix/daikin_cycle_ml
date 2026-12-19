"""A deferred transfer must leave the previous writer effective."""
from dataclasses import replace

import pytest

from tests.test_1086_fleet import CASES, make


@pytest.mark.parametrize("name", CASES)
async def test_deferred_takeover(hass, tmp_path, name):
    s = await make(hass, tmp_path, name)
    initial = s.live.conditions
    assert await s.run(return_due=True) == "release_pending"
    for reason in ("learning_paused", "hot_water_priority", "forecast_conflict", "defrost_rescheduled"):
        assert await s.run(return_due=False, conditions=replace(initial, veto=reason)) == reason
        assert s.live.legacy == "enabled"
        assert not s.history and not s.calls
    assert await s.run(conditions=initial) == "disabling"
    assert await s.run() == "native"
    assert await s.run(cleanup=True, conditions=replace(initial, veto="learning_paused")) == "learning_paused"
    assert s.history == ["disable"] and not s.calls
    assert await s.run(rollback=True) == "enabling"
    assert await s.run() == "restored"
    assert s.history == ["disable", "enable"]
