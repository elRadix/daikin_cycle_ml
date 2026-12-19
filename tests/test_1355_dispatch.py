"""Last gateway checks with mixed profiles, interrupted curves and SQLite recovery."""
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.native_fleet import sweep
from tests.test_1086_fleet import CASES, CURVE, MILD, PRICE, ROOM, SUN, make


@pytest.mark.parametrize("name", CASES)
async def test_release_after_handoff_blocks_new_intent(hass, tmp_path, name):
    s = await make(hass, tmp_path, name)
    await s.start()
    assert await s.run(return_due=True) == "release_pending"
    assert await s.run() == "release_pending"
    assert not s.calls
    assert await s.run(rollback=True) == "enabling"
    assert await s.run() == "restored"


@pytest.mark.parametrize("count", [1, 2, 3])
async def test_mid_curve_release_reverses_confirmed_prefix(hass, tmp_path, count):
    s = await make(hass, tmp_path, CURVE)
    initial = s.live.conditions.readings
    await s.start()
    for _ in range(count):
        assert await s.run() == "sending"
        s.observe()
        assert await s.run() == "confirmed"
    for index in reversed(range(count)):
        assert await s.run(return_due=True) == "returning"
        assert s.calls[-1][1]["entity_id"] == s.calls[index][1]["entity_id"]
        assert await s.run() == "waiting_readback"
        s.observe()
        assert await s.run() == "confirmed"
    assert s.live.conditions.readings == initial
    assert await s.run() == "release_pending"
    assert len(s.calls) == 2 * count


@pytest.mark.parametrize("pair", [(ROOM, MILD), (CURVE, SUN), (PRICE, CURVE), (PRICE, SUN)])
@pytest.mark.parametrize("reverse", [True, False])
async def test_semantic_conflict_before_either_handoff(hass, tmp_path, pair, reverse):
    ports = {}
    for name in pair[::(-1 if reverse else 1)]:
        path = tmp_path / name
        path.mkdir()
        site = await make(hass, path, name)
        ports[name] = site
    if SUN in ports:
        sun = ports[SUN]
        sun.live = replace(sun.live, conditions=replace(sun.live.conditions, targets=("number.alias",)))
    a, b = ports.values()
    assert set(a.live.conditions.targets).isdisjoint(b.live.conditions.targets)
    for _ in range(2):
        result = await sweep(a.journal, a.profiles, ports, a.now)
        assert all(result[key] == "resource_in_use" for key in pair)
        assert all(not site.calls and not site.history for site in ports.values())
