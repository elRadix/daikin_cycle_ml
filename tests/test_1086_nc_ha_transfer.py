"""HA lifecycle with real automation toggles, an isolated service and durable fake ownership."""
from dataclasses import replace

import pytest

from homeassistant.exceptions import HomeAssistantError
from tests import test_574_blueprints as bp
from tests.native_backend_replay import V2, P12
from tests.native_mock_trim_migration import Interrupted
from tests.test_1086_nc5_upgrade import Upgrade


async def transition(hass, trial, *, rollback=False, denied=False):
    """Stop after recording intent. Only the HA entity can witness a toggle."""
    effect = "enable" if rollback else "disable"
    world = trial.world
    if trial.unresolved():
        world.native_hold = True
    for _ in range(24):
        assert not (world.enabled and world.native != "off")
        try:
            phase = trial.restart().advance(rollback=rollback, cut="before_" + effect)
        except Interrupted:
            assert trial.restart().history()[-1] == "pending_" + effect
            assert world.native == "off"
            if not denied:
                await hass.services.async_call("automation", "turn_on" if rollback else "turn_off",
                                               {"entity_id": "automation.bp"}, blocking=True)
            state = hass.states.get("automation.bp")
            assert state.state in ("on", "off")
            world.enabled = state.state == "on"
            world.running = bool(state.attributes["current"])
            continue
        if phase in ("cleanup_pending", "restored", "deferred", "paused"):
            return phase
    pytest.fail("unbounded HA transfer")


@bp.HASS
@pytest.mark.parametrize("backend", ["onecta", P12, V2])
@pytest.mark.parametrize("mode", ["ask", "act"])
@pytest.mark.parametrize("fault", ["exact", "expired", "reenabled", "timeout", "return_timeout",
                                   "deny_disable", "deny_enable", "authority", "manual", "state_lost"])
async def test_ha_handoff(hass, tmp_path, backend, mode, fault, freezer):
    freezer.move_to("2026-12-14T12:01:30+00:00")
    path = tmp_path / "upgrade.db"

    def boot(original=None):
        return Upgrade(path, mode, backend=backend, managed=False, original=original, continuity=fault != "authority")

    trial = boot()
    calls = await bp._setup(hass, tmp_path, bp.TRIM, trial.installed.inputs, bp._automation_attrs())
    from custom_components.daikin_cycle_ml.loaded_blueprint import original_inputs
    loaded = hass.data["automation"].get_entity("automation.bp")
    inputs = original_inputs(loaded, trial.installed.path)
    assert inputs == trial.installed.inputs
    config = {"alias": "bp", "id": "bp", "use_blueprint": {"path": trial.installed.path, "input": inputs}}
    trial = boot(config)
    target = trial.selected.target
    initial = trial.sample.offset
    sensor = "sensor.nc_test_readback"
    hass.states.async_set(sensor, str(initial.magnitude))
    sent = []

    def eligible():
        owner = hass.states.get("automation.bp")
        if owner is None or owner.state != "off" or owner.attributes["current"]:
            trial.world.fenced = True
            trial.world.native = "off"
        return not trial.world.fenced and trial.world.native == mode

    async def write(call):
        assert eligible() and call.data["channel"] == target
        sent.append(call.data["value"])
        if fault == "timeout" or (fault == "return_timeout" and len(sent) == 2):
            raise HomeAssistantError("test transport unavailable")
        hass.states.async_set(sensor, str(sent[-1]), {"sequence": len(sent)})

    async def transport(quantity):
        try:
            await hass.services.async_call("nc_fixture", "apply", {"channel": target, "value": quantity.magnitude},
                                           blocking=True)
        except HomeAssistantError:
            return None
        observed = hass.states.get(sensor)
        assert observed.attributes["sequence"] == len(sent)
        return replace(initial, magnitude=float(observed.state))

    def read_held():
        if fault == "manual":
            hass.states.async_set(sensor, str(initial.magnitude))
        if fault == "state_lost":
            hass.states.async_remove(sensor)
        observed = hass.states.get(sensor)
        return replace(initial, magnitude=float(observed.state)) if observed else None

    hass.services.async_register("nc_fixture", "apply", write)
    try:
        trial.restart().prepare()
        phase = await transition(hass, trial, denied=fault == "deny_disable")
        if fault == "deny_disable" or (fault == "authority" and mode == "act"):
            assert phase == ("paused" if fault == "deny_disable" else "deferred")
            assert hass.states.is_state("automation.bp", "on") and not sent
            return
        assert phase == "cleanup_pending" and eligible()
        if fault == "reenabled":
            await hass.services.async_call("automation", "turn_on", {"entity_id": "automation.bp"}, blocking=True)
        cut = {"reenabled": "rebind", "expired": "expired"}.get(fault, "exact")
        folder = tmp_path / "journal"
        folder.mkdir()
        count = await trial.tick(hass, folder, mode, cut, transport=transport, recheck=eligible, read_held=read_held)
        assert count == len(sent)
        assert not calls["number.set_value"] and not calls["climate.set_temperature"]
        cold = boot(config)
        cold.world = replace(trial.world, native_hold=False, enabled=hass.states.is_state("automation.bp", "on"))
        assert not await cold.tick(hass, folder, mode, "exact", transport=transport, recheck=eligible)
        if fault in ("expired", "reenabled", "timeout", "return_timeout", "manual", "state_lost"):
            assert count == {"timeout": 1, "return_timeout": 2, "manual": 1, "state_lost": 1}.get(fault, 0)
            assert cold.unresolved()
            assert await transition(hass, cold, rollback=True) == "paused"
            assert cold.world.fenced
            return
        assert sent == [initial.magnitude + 1, initial.magnitude]
        assert float(hass.states.get(sensor).state) == initial.magnitude
        assert not cold.unresolved()
        denied = fault == "deny_enable"
        assert await transition(hass, cold, rollback=True, denied=denied) == ("paused" if denied else "restored")
        assert cold.world.native == "off" and cold.world.original == trial.world.original
        assert hass.states.is_state("automation.bp", "off" if denied else "on")
    finally:
        hass.services.async_remove("nc_fixture", "apply")
        await bp._stop(hass)
