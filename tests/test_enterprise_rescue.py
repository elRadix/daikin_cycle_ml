"""Loss-of-supervision recovery witnesses (HA registry, durable SQLite and mock services)."""
import time
import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.exceptions import HomeAssistantError
from tests.test_1538_self_confirmed_heating import blueprint, unit, real_reload  # noqa:F401
from custom_components.daikin_cycle_ml import native_self_check as check

@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_rescue_cannot_restore_reassigned_entity(hass, unit):
    s = unit
    await s.scan("off", "off")
    assert await s.scan("off", "off") == "holding"
    # The original registry row is gone; HA reuses the visible entity ID.
    registry = er.async_get(hass)
    old = registry.async_get(s.climate)
    registry.async_update_entity(s.climate, new_entity_id=s.climate + "_old")
    hass.states.async_remove(s.climate)
    replaced = registry.async_get_or_create("climate", old.platform, old.unique_id + "_replacement",
        config_entry=hass.config_entries.async_get_entry(old.config_entry_id),
        device_id=old.device_id, suggested_object_id=s.climate.split(".")[1])
    assert replaced.entity_id == s.climate and replaced.id != old.id
    hass.states.async_set(s.climate, "off")
    s.runtime.supervised[s.name] = time.time() - check.LOST_S - 1
    assert not await check.rescue(s.runtime, "lost", s.name)
    assert len(s.calls) == 1

@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_rescue_refuses_retained_ownership(hass, unit):
    s = unit
    await s.scan("off", "off")
    assert await s.scan("off", "off") == "holding"
    hass.states.async_set(s.climate, "off", {"retained": True}, force_update=True)
    s.runtime.supervised[s.name] = time.time() - check.LOST_S - 1
    assert not await check.rescue(s.runtime, "lost", s.name)
    assert len(s.calls) == 1
    hass.states.async_set(s.climate, "off", force_update=True)
    assert await check.rescue(s.runtime, "lost", s.name)
    assert len(s.calls) == 2

@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_rescue_timeout_keeps_obligation_and_retry(hass, unit):
    s = unit
    await s.scan("off", "off")
    assert await s.scan("off", "off") == "holding"
    async def timeout(call):
        raise TimeoutError("transport did not answer")
    hass.services.async_register("climate", "set_hvac_mode", timeout)
    s.runtime.supervised[s.name] = time.time() - check.LOST_S - 1
    assert not await check.rescue(s.runtime, "lost", s.name)
    assert await hass.async_add_executor_job(check._held, s.runtime.journal, s.name)

@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_legacy_effect_without_actuator_pin_cannot_be_rebound(hass, unit):
    import sqlite3
    from contextlib import closing
    s = unit
    await s.scan("off", "off")
    assert await s.scan("off", "off") == "holding"
    # Same durable held effect as a pre-upgrade record: identity is absent.
    def forget_pin():
        with closing(sqlite3.connect(s.runtime.journal.path)) as db, db:
            db.execute("DELETE FROM model_state WHERE key=?", ("native.runtime.recovery_target.1." + s.name,))
    await hass.async_add_executor_job(forget_pin)
    s.runtime.supervised[s.name] = time.time() - check.LOST_S - 1
    assert not await check.rescue(s.runtime, "lost", s.name)
    assert len(s.calls) == 1
    assert await hass.async_add_executor_job(check._held, s.runtime.journal, s.name)
    # This is not a permanent denial of restitution. The full normal route
    # still proves the original stored binding and independent readback.
    s.auto.update(outdoor_c=1, running=False, safe_to_adjust=False)
    await s.scan("off", "off")
    assert [c.data["hvac_mode"] for c in s.calls] == ["off", "heat"]
    await s.scan("heat", "on", tick=30)
    s.auto.update(outdoor_c=12, room_c=19)
    await s.scan("heat", "on")
    assert not (await hass.async_add_executor_job(check._held, s.runtime.journal, s.name))


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_rescue_rechecks_target_after_sqlite_return_marker(hass, unit, monkeypatch):
    s = unit
    await s.scan("off", "off")
    assert await s.scan("off", "off") == "holding"
    submit = hass.async_add_executor_job

    def wrapped(fn, *args):
        job = submit(fn, *args)
        if fn is not check._returning:
            return job
        async def changed():
            result = await job
            # A restored/retained state arrives while SQLite writes pending return.
            hass.states.async_set(s.climate, "off", {"retained": True}, force_update=True)
            return result
        return changed()

    monkeypatch.setattr(hass, "async_add_executor_job", wrapped)
    s.runtime.supervised[s.name] = time.time() - check.LOST_S - 1
    assert not await check.rescue(s.runtime, "lost", s.name)
    assert len(s.calls) == 1
    _, effect = await submit(check._held, s.runtime.journal, s.name)
    assert effect.pending == -1 and effect.returning


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_a_stop_from_before_the_update_gets_its_pin_while_supervised(hass, unit):
    """Without a pin the rescue refuses. One supervised scan after the update proves the route and stores it."""
    import sqlite3
    from contextlib import closing
    s = unit
    await s.scan("off", "off")
    assert await s.scan("off", "off") == "holding"
    key = "native.runtime.recovery_target.1." + s.name

    def pin(remove=False):
        with closing(sqlite3.connect(s.runtime.journal.path)) as db, db:
            if remove:
                db.execute("DELETE FROM model_state WHERE key=?", (key,))
            return db.execute("SELECT value_json FROM model_state WHERE key=?", (key,)).fetchone()

    before = pin()
    assert before and pin(remove=True) is None
    assert await s.scan("off", "off") == "holding"
    assert pin() == before
    s.runtime.supervised[s.name] = time.time() - check.LOST_S - 1
    assert await check.rescue(s.runtime, "lost", s.name)
    assert [c.data["hvac_mode"] for c in s.calls] == ["off", "heat"]
