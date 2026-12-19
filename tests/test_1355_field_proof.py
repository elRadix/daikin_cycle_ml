"""Private field evidence under real HA services and isolated SQLite journals."""
from dataclasses import replace
import time

import pytest

from custom_components.daikin_cycle_ml.native_acceptance import review, route_cycles
from custom_components.daikin_cycle_ml.native_provider import Blocked
from tests.test_1086_device_reports import reporter, tick
from tests.test_1086_fleet import CURVE, ROOM, make
from tests.test_1086_live_routes import HOT, MILD, SUN


@pytest.mark.parametrize("name", [MILD, SUN, HOT])
async def test_equipment_binding_and_policy_change(hass, tmp_path, freezer, name, monkeypatch):
    s = await reporter(hass, tmp_path, freezer, name)
    identity = dict(model="Test model", firmware="2.0", zone="main")
    s.pin.update(field_since=time.time()-5, equipment=identity)
    s.save()
    for seq, bad in enumerate([None, {}, dict(identity, zone="secondary"),
                               dict(identity, firmware="2.1"), dict(identity, model="other")], 1):
        await s.call(await s.packet(seq, equipment=bad), "equipment_changed")
    await s.call(await s.packet(6, equipment=identity))
    tick(s, freezer)
    await s.call(await s.packet(7, equipment=identity))
    assert s.owner.field.samples[name].repeated
    status = await review(s.runtime)
    assert "Test model" not in str(status)
    assert status["backends"][s.scope["backend"]]["trials"][name]["missing"] == ["pending"]
    await s.call(await s.packet(8), "equipment_changed")
    assert name not in s.owner.field.samples
    s.pin["equipment"] = dict(identity, firmware=" ")
    s.save()
    await s.call(await s.packet(9, equipment=s.pin["equipment"]), "equipment_changed")
    # Revocation while the status snapshot is being assembled invalidates it.
    from custom_components.daikin_cycle_ml import native_acceptance
    original = native_acceptance.refresh
    async def revoke(runtime):
        pins = await original(runtime)
        s.path.unlink(missing_ok=True)
        return pins
    monkeypatch.setattr(native_acceptance, "refresh", revoke)
    with pytest.raises(Blocked, match="field_changed"):
        await review(s.runtime)
    assert not s.calls


@pytest.mark.parametrize("name,points,complete", [(ROOM, 1, 1), (CURVE, 2, 0), (CURVE, 4, 1)])
async def test_only_complete_sequences_count(hass, tmp_path, name, points, complete):
    s = await make(hass, tmp_path, name)
    await s.start()
    start = s.now
    async def count(since=start):
        return await hass.async_add_executor_job(route_cycles, s.journal, name, s.live, since)
    assert await count() == 0
    for _ in range(points):
        assert await s.run(meter_pin="paired", meter_at=s.now) == "sending"
        s.observe()
        assert await s.run(meter_at=s.now) == "confirmed"
    with pytest.raises(Blocked, match="pending"):
        await count()
    for _ in range(points):
        assert await s.run(rollback=True) == "returning"
        s.observe()
        assert await s.run(meter_at=s.now) == "confirmed"
    assert await count() == complete
    assert await count(s.now) == 0
    s.live = replace(s.live, meter_pin="changed")
    assert await count() == 0
    assert len(s.calls) == points * 2
