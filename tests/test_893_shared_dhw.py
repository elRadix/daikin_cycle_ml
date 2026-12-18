"""#893: shipped Solar and Smart HA YAML, real arbiter, fake bridge."""
from __future__ import annotations

import asyncio
import json
import shutil
import time
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml import blueprint_support, control, dhw_actuator
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import control_hold, control_tracker
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, Event, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from tests.test_574_blueprints import BP_ROOT, DCM, HASS, _automation_attrs
from tests.test_641_solar_boost_bp import _solar
from tests.test_642_smart_hot_water_bp import _plan

SWITCH = "switch.hp_dhw"
SOLAR = "automation.solar"
SMART = "automation.smart"
CTRL = "sensor.dcm_control"


async def _fixture(hass, tmp_path, monkeypatch, *, mode="act", register=True, pre_upgrade=False):
    # Recreate a pre-upgrade writer only for historical arbitration and
    # recovery tests. Current policy is exercised with the same stale sensor.
    if pre_upgrade:
        monkeypatch.setattr(control, "registered", lambda _hass, name: False)
    hass.config.config_dir = str(tmp_path)
    dest = tmp_path / "blueprints" / "automation" / "daikin_cycle_ml"
    dest.mkdir(parents=True)
    for name in ("smart_hot_water", "solar_boost"):
        f = f"{name}.yaml"
        shutil.copy(BP_ROOT / "automation" / "daikin_cycle_ml" / f, dest / f)
    entry = MockConfigEntry(domain=DOMAIN, state=ConfigEntryState.LOADED)
    entry.add_to_hass(hass)
    coord = SimpleNamespace(entry=entry)
    entry.runtime_data = coord
    tracker = coord.control = control.ControlTracker(hass, coord, entry.entry_id)
    tracker._store = SimpleNamespace(async_save=AsyncMock(), async_delay_save=lambda *_: None)
    mapped = {"p1p2": {"dhw_boost": SWITCH}}
    monkeypatch.setattr(blueprint_support, "controls_cached", lambda *_: mapped)
    monkeypatch.setattr(dhw_actuator, "SOLAR_GRACE_S", 0.02)
    reg = er.async_get(hass)
    reg.async_get_or_create("sensor", DOMAIN, "synthetic_cycle", suggested_object_id="daikin_cycle_ml_cycle_state")
    hass.states.async_set(SWITCH, "off")
    attrs = _automation_attrs(automation={"solar_boost": _solar(), "dhw_boost": _plan(), "room_c": 20.0})
    attrs.update(controls=mapped, configured_entry_id=entry.entry_id)
    attrs["entity_map"]["sensor"]["control"] = CTRL
    hass.states.async_set(DCM, "running", attrs)
    hass.states.async_set(CTRL, "ok", {"act_gate": {SOLAR: {"allowed": True}, SMART: {"allowed": True}}})
    if register:
        control.async_register_control_service(hass)
    async_mock_service(hass, DOMAIN, "notify")
    on = async_mock_service(hass, "switch", "turn_on")
    off = async_mock_service(hass, "switch", "turn_off")
    cfg = {"automation": [{"id": short, "alias": short,
                           "use_blueprint": {"path": f"daikin_cycle_ml/{name}.yaml",
                                             "input": {"run_mode": run_mode, "method": "switch",
                                                       "control_entity": SWITCH, **options}}}
                          for short, name, run_mode, options in [
                              ("solar", "solar_boost", mode, {"min_on_min": 0}),
                              ("smart", "smart_hot_water", "act", {"strategy": "extra"})]]}
    assert await async_setup_component(hass, "automation", cfg)
    await hass.async_block_till_done()
    return tracker, on, off, attrs


async def _trigger(hass, *autos):
    for auto in autos:
        await hass.services.async_call("automation", "trigger", {"entity_id": auto}, blocking=False)
    await asyncio.sleep(.035)
    await hass.async_block_till_done()


@HASS
@pytest.mark.parametrize("order", [(SMART, SOLAR), (SOLAR, SMART)])
async def test_real_blueprints_arbitrate_before_delayed_readback(hass: HomeAssistant, tmp_path: Path,
                                                               monkeypatch, order) -> None:
    tracker, on, off, attrs = await _fixture(hass, tmp_path, monkeypatch, pre_upgrade=True)
    await _trigger(hass, *order)
    assert [r.data["entity_id"] for r in on] == [SWITCH]
    assert hass.states.get(SWITCH).state == "off"  # mocked bridge has not replied
    assert tracker.state["held"][SWITCH]["automation"] == SOLAR
    assert SMART not in tracker.state["controllers"]
    await _trigger(hass, SMART)   # stale control sensor and an additional run
    assert len(on) == 1
    # Recreate the runtime from exactly the data handed to Store (HA readback came later).
    tracker.state = control_tracker.normalize(json.loads(json.dumps(tracker.state)))
    hass.states.async_set(SWITCH, "on")
    held = control_hold.view(tracker.state, time.time())["held"]
    hass.states.async_set(CTRL, "ok", {"held": held})
    attrs["automation"]["solar_boost"] = _solar(False, "defrost")
    hass.states.async_set(DCM, "running", attrs)
    await _trigger(hass, SOLAR, SMART)
    await _trigger(hass, SOLAR, SMART)     # the held snapshot intentionally stays stale
    assert len(off) == len(on) == 1 and SWITCH not in tracker.state["held"]


@HASS
@pytest.mark.parametrize("reason", ["advise", "closed_gate", "no_window"])
async def test_not_eligible_solar_cannot_reserve_the_tank(hass: HomeAssistant, tmp_path: Path,
                                                        monkeypatch, reason: str) -> None:
    tracker, on, _off, attrs = await _fixture(hass, tmp_path, monkeypatch, pre_upgrade=True,
                                              mode="advise" if reason == "advise" else "act")
    if reason == "closed_gate":
        hass.states.async_set(CTRL, "ok", {"act_gate": {SOLAR: {"allowed": False}, SMART: {"allowed": True}}})
    if reason == "no_window":
        attrs["automation"]["solar_boost"] = _solar(False, "defrost")
        hass.states.async_set(DCM, "running", attrs)
    await _trigger(hass, SOLAR, SMART)
    assert len(on) == 1 and tracker.state["held"][SWITCH]["automation"] == SMART


@HASS
async def test_updated_blueprints_without_dispatch_service_do_not_write(hass: HomeAssistant, tmp_path: Path,
                                                                          monkeypatch) -> None:
    _tracker, on, off, _attrs = await _fixture(hass, tmp_path, monkeypatch, register=False)
    await _trigger(hass, SOLAR, SMART)
    assert not on and not off

async def test_bound_aliases_share_a_tank_but_distinct_entries_do_not(hass: HomeAssistant, monkeypatch) -> None:
    number, heater, second = "number.hp_dhw", "water_heater.hp", "number.other_dhw"
    stores = { "a": {SWITCH, number, heater}, "b": {second} }
    monkeypatch.setattr(control.ControlTracker, "_known_dhw_targets", lambda self: stores[self.entry_id])
    monkeypatch.setattr(dhw_actuator, "SOLAR_GRACE_S", 0)
    a, b = [control.ControlTracker(hass, SimpleNamespace(), key) for key in ("a", "b")]
    for tracker in (a, b):
        tracker._store = SimpleNamespace(async_save=AsyncMock(), async_delay_save=lambda *_: None)
    hass.states.async_set(SWITCH, "off")
    from tests.test_646_dhw_ownership import register
    for target, current in ((number, "51"), (second, "49")):
        register(hass, target)
        hass.states.async_set(target, current, {"ram_only": True, "restoring": False, "held": -1})
    hass.states.async_set(heater, "eco", {"temperature": 51})
    on = async_mock_service(hass, "switch", "turn_on")
    nums = async_mock_service(hass, "number", "set_value")
    mode = async_mock_service(hass, "water_heater", "set_operation_mode")
    context = Context()

    def data(entity, method, old, new, *, bp="smart_hot_water", auto=SMART, operation="start"):
        return {"entity": entity, "method": method, "operation": operation, "automation": auto,
                "blueprint": bp, "kind": "start", "old": old, "new": new, "max_hold_h": 2}

    assert (await a.async_dhw_write(data(SWITCH, "switch", "off", "on", bp="solar_boost", auto=SOLAR),
                                    context, [b]))["applied"]
    for entity, method, old, new in [(number, "target", 51, 56), (heater, "performance", "eco", "performance")]:
        assert not (await a.async_dhw_write(data(entity, method, old, new), context, [b]))["applied"]
    # Even the current owner cannot start a second alias of the same physical tank.
    assert not (await a.async_dhw_write(data(number, "target", 51, 56, bp="solar_boost", auto=SOLAR),
                                        context, [b]))["applied"]
    assert len(on) == 1 and not nums and not mode
    assert (await b.async_dhw_write(data(second, "target", 49, 54), context, [a]))["applied"]
    assert [c.data["entity_id"] for c in nums] == [second]
    # Another loaded entry explicitly configured to the same HA switch cannot bypass exact ownership.
    assert not (await b.async_dhw_write(data(SWITCH, "switch", "off", "on"), context, [a]))["applied"]
    # Real external service event relinquishes this hold and prevents an immediate re-take.
    a._on_call(Event("call_service", {"domain": "switch", "service_data": {"entity_id": SWITCH, "service": "turn_off"}},
                     context=Context(user_id="manual-user")))
    assert SWITCH not in a.state["held"]
    assert not (await a.async_dhw_write(data(number, "target", 51, 56), context, [b]))["applied"]
    assert not (await a.async_dhw_write(data(SWITCH, "switch", None, None, bp="solar_boost", auto=SOLAR,
                                          operation="release"), context, [b]))["applied"]
    a.state["dhw_cooldowns"].clear()
    assert (await a.async_dhw_write(data(heater, "performance", "eco", "performance"), context, [b]))["applied"]
    assert mode[-1].data["operation_mode"] == "performance"
    # Failsafe after a restart reads the observed value, then restores it exactly once.
    a.state = control_tracker.normalize(json.loads(json.dumps(a.state)))
    hass.states.async_set(heater, "performance", {"temperature": 51})
    await asyncio.gather(a.async_release([heater], "shutdown"), a.async_release([heater], "shutdown"))
    assert [call.data["operation_mode"] for call in mode] == ["performance", "eco"]

@HASS
@pytest.mark.parametrize("pre_upgrade", [False, True])
async def test_dispatch_denies_read_only_user_wrong_entry_and_closed_gate(
    hass: HomeAssistant, tmp_path: Path, monkeypatch, hass_read_only_user, pre_upgrade,
) -> None:
    tracker, on, _, _ = await _fixture(hass, tmp_path, monkeypatch, pre_upgrade=pre_upgrade)
    wrong = MockConfigEntry(domain=DOMAIN, state=ConfigEntryState.LOADED)
    wrong.add_to_hass(hass)
    wrong.runtime_data = SimpleNamespace(control=control.ControlTracker(hass, SimpleNamespace(), wrong.entry_id))
    payload = {"entry_id": tracker.entry_id, "automation": SOLAR, "blueprint": "solar_boost",
               "entity": SWITCH, "method": "switch", "operation": "start", "old": "off", "new": "on"}
    with pytest.raises(Unauthorized):
        await hass.services.async_call(DOMAIN, control.SERVICE_DHW_WRITE, payload, blocking=True,
                                       return_response=True, context=Context(user_id=hass_read_only_user.id))
    assert await hass.services.async_call(DOMAIN, control.SERVICE_DHW_WRITE, {**payload, "entry_id": wrong.entry_id},
                                          blocking=True, return_response=True) == {"applied": False}
    hass.states.async_set(CTRL, "ok", {"act_gate": {SOLAR: {"allowed": False}}})
    assert await hass.services.async_call(DOMAIN, control.SERVICE_DHW_WRITE, payload, blocking=True,
                                          return_response=True) == {"applied": False}
    assert not on


@HASS
async def test_incomplete_dispatch_keeps_readback_safe(hass: HomeAssistant, tmp_path: Path, monkeypatch) -> None:
    tracker, on, off, _ = await _fixture(hass, tmp_path, monkeypatch, pre_upgrade=True)
    data = {"entity": SWITCH, "method": "switch", "operation": "start", "automation": SOLAR,
            "blueprint": "solar_boost", "kind": "hold", "old": "off", "new": "on", "max_hold_h": 2}
    ctx = Context()
    # A stop or mode change that occurs during persistence must beat a queued start.
    checks = iter((True, False))
    assert not (await tracker.async_dhw_write(data, ctx, [], lambda: next(checks)))["applied"]
    assert not on and not tracker.state["held"]
    save = tracker._store.async_save

    async def manual_change(_):
        tracker.state["held"].pop(SWITCH, None)

    tracker._store.async_save = manual_change
    try:
        assert not (await tracker.async_dhw_write(data, ctx, []))["applied"]
        assert not on
    finally:
        tracker._store.async_save = save
    # Stale readbacks, no-op and malformed target writes do not take ownership.
    hass.states.async_set(SWITCH, "unavailable")
    assert not (await tracker.async_dhw_write(data, ctx, []))["applied"]
    hass.states.async_set(SWITCH, "off")
    for update in ({"old": "on"}, {"new": "off"}, {"new": "unknown"}):
        assert not (await tracker.async_dhw_write(data | update, ctx, []))["applied"]
    assert (await tracker.async_dhw_write(data, ctx, []))["applied"]
    assert not (await tracker.async_dhw_write(data | {"operation": "release"}, ctx, []))["applied"]
    assert SWITCH in tracker.state["held"] and not off
    assert not await tracker.async_release([SWITCH], "test") and SWITCH in tracker.state["held"]
    hass.states.async_set(SWITCH, "unavailable")
    assert not await tracker.async_release([SWITCH], "test") and SWITCH in tracker.state["held"]
    assert not (await tracker.async_dhw_write(data | {"operation": "refresh"}, ctx, []))["applied"]
    hass.states.async_set(SWITCH, "on")
    assert (await tracker.async_dhw_write(data | {"operation": "refresh"}, ctx, []))["applied"]
    assert len(on) == 2 and not off


@HASS
async def test_owner_reconciles_unchanged_value_only_after_pending_readback_expires(
    hass: HomeAssistant, tmp_path: Path, monkeypatch,
) -> None:
    tracker, on, off, _ = await _fixture(hass, tmp_path, monkeypatch, pre_upgrade=True)
    await _trigger(hass, SOLAR)
    assert len(on) == 1 and hass.states.get(SWITCH).state == "off"
    assert not await tracker.async_release([SWITCH], "shutdown")
    tracker.state["held"][SWITCH]["max_until"] = time.time() - 1
    result = await tracker.async_release([SWITCH], "expired")
    assert result[0]["reason"] == "already back at the usual setting"
    assert not off


@pytest.mark.parametrize(("blueprint", "backend", "state", "inputs", "expected"), [
    ("solar_boost", {"p1p2": {"dhw_boost": SWITCH}}, None, {}, {(SWITCH, "switch")}),
    ("solar_boost", {"espaltherma_v2": {"dhw_boost": SWITCH}}, None, {}, {(SWITCH, "switch")}),
    ("solar_boost", {"espaltherma_v2": {"dhw_target": "number.tank"}}, None, {}, {("number.tank", "target")}),
    ("solar_boost", {"onecta": {"dhw": "water_heater.tank"}}, "eco", {},
     {("water_heater.tank", "performance")}),
    ("solar_boost", {"onecta": {"dhw": "water_heater.tank"}}, None, {}, set()),
    ("smart_hot_water", {"onecta": {"dhw": "water_heater.tank"}}, "eco", {},
     {("water_heater.tank", "temperature")}),
    ("smart_hot_water", {"espaltherma_v2": {"dhw_target": "number.tank"}}, None, {},
     {("number.tank", "target")}),
    ("smart_hot_water", {}, None, {"method": "notify", "control_entity": SWITCH}, set()),
    ("smart_hot_water", {}, None, {"temp_entity": "number.tank"}, {("number.tank", "target")}),
])
def test_active_target_matches_installed_backend(hass, blueprint, backend, state, inputs, expected) -> None:
    if state:
        hass.states.async_set("water_heater.tank", state, {
            "operation_list": ["eco", "performance"], "supported_features": 1,
        })
    info = {"blueprint": blueprint, "source_controls": backend, "inputs": inputs}
    assert control._dhw_targets(hass, info) == expected


@HASS
async def test_api_requires_matching_approved_ask_and_enabled_act(hass, tmp_path, monkeypatch):
    tracker, on, _, _ = await _fixture(hass, tmp_path, monkeypatch, mode="ask", pre_upgrade=True)
    payload = {"entry_id": tracker.entry_id, "automation": SOLAR, "blueprint": "solar_boost",
               "entity": SWITCH, "method": "switch", "operation": "start", "old": "off", "new": "on"}

    async def submit(**changes):
        return (await hass.services.async_call(DOMAIN, control.SERVICE_DHW_WRITE, payload | changes,
                                               blocking=True, return_response=True))["applied"]

    assert not await submit(entity="switch.another_tank")
    assert not await submit()
    assert not await submit(advice_id="approve_this")
    approval = {"id": "approve_this", "automation": SOLAR, "blueprint": "solar_boost",
                "status": "approved", "ts": time.time(), "expires_ts": time.time() - 5}
    tracker.state["advice"] = [approval]
    assert not await submit(advice_id="approve_this")
    approval.update(expires_ts=time.time() + 300)
    assert await submit(advice_id="approve_this")
    assert len(on) == 1
    # A loaded entry with no controller must not dispatch anything.
    no_ctrl = MockConfigEntry(domain=DOMAIN, state=ConfigEntryState.LOADED)
    no_ctrl.add_to_hass(hass)
    no_ctrl.runtime_data = SimpleNamespace()
    assert not await submit(entry_id=no_ctrl.entry_id)
    instance = control.discover_instances(hass)[SOLAR]
    monkeypatch.setattr(control, "discover_instances", lambda _: {
        SOLAR: instance | {"inputs": instance["inputs"] | {"run_mode": "advise"}}})
    assert not control._dhw_authorized(hass, tracker, payload)
    assert len(on) == 1


async def test_shutdown_preserves_newer_manual_value_and_a_failed_restore(hass, monkeypatch):
    tank = "number.local_tank"
    tr = control.ControlTracker(hass, SimpleNamespace(), "local")
    tr._store = SimpleNamespace(async_save=AsyncMock(), async_delay_save=lambda *_: None)
    row = {"automation": SMART, "blueprint": "smart_hot_water", "dhw_method": "target",
           "normal": 49, "value": 54, "max_until": time.time() + 300}
    tr.state["held"][tank] = dict(row)
    hass.states.async_set(tank, "55")  # an external write must not be overwritten
    service = async_mock_service(hass, "number", "set_value")
    result = await tr.async_release([tank], "shutdown")
    assert not service and result[0]["reason"] == "changed outside the blueprint"
    tr.state["held"][tank] = dict(row)
    hass.states.async_set(tank, "54")

    async def failed_restore(_call):
        raise HomeAssistantError("temporary bridge disconnect")

    hass.services.async_register("number", "set_value", failed_restore)
    assert (await tr.async_release([tank], "shutdown"))[0]["ok"] is False
    assert tank in tr.state["held"]
    service = async_mock_service(hass, "number", "set_value")
    assert (await tr.async_release([tank], "retry"))[0]["ok"] is True
    assert service[0].data["value"] == 49
    assert dhw_actuator.cooling(tr.state, tank, time.time())  # no group scope needed for a lone override
    tr.state["held"][tank] = dict(row)

    @asynccontextmanager
    async def manual_while_waiting(_hass, _target, _scope):
        tr.state["held"].pop(tank)
        yield

    monkeypatch.setattr(dhw_actuator, "claim_lock", manual_while_waiting)
    assert not await tr.async_release([tank], "shutdown")
    assert len(service) == 1


async def test_manual_command_during_unscoped_release_wins(hass):
    tr = control.ControlTracker(hass, SimpleNamespace(), "local")
    tr._store = SimpleNamespace(async_save=AsyncMock(), async_delay_save=lambda *_: None)
    hass.states.async_set(SWITCH, "on")
    data = {"entity": SWITCH, "method": "switch", "operation": "release", "automation": SOLAR,
            "blueprint": "solar_boost", "kind": "release", "old": "on", "new": "off", "max_hold_h": 2}

    def prepare(normal):
        tr.state["held"][SWITCH] = {"automation": SOLAR, "blueprint": "solar_boost", "dhw_method": "switch",
                                    "value": "on", "normal": normal, "max_until": time.time() + 120}

    prepare("unsupported")
    assert not (await tr.async_dhw_write(data, Context(), []))["applied"]
    prepare("off")
    off = async_mock_service(hass, "switch", "turn_off")
    assert (await tr.async_dhw_write(data, Context(), []))["applied"]
    assert len(off) == 1

    async def move_ownership(_call):
        tr._on_call(Event("call_service", {"service": "turn_off", "service_data": {"entity_id": SWITCH}},
                          context=Context(user_id="local-user")))

    tr._watched = frozenset({SWITCH})
    prepare("off")
    hass.services.async_register("switch", "turn_off", move_ownership)
    assert not (await tr.async_dhw_write(data, Context(), []))["applied"]
    assert SWITCH not in tr.state["held"]
    assert dhw_actuator.cooling(tr.state, SWITCH, time.time())
    tr.report({"automation": SOLAR, "blueprint": "solar_boost", "entity": SWITCH, "kind": "observe"})
    assert tr.state["controllers"][SOLAR]["last"].get("observe") is not None

@HASS
@pytest.mark.parametrize("order", [(SMART, SOLAR), (SOLAR, SMART)])
async def test_v2_stale_legacy_grants_never_start_either_writer(hass, tmp_path, monkeypatch, order):
    tracker, on, off, _ = await _fixture(hass, tmp_path, monkeypatch)
    assert all(hass.states.get(CTRL).attributes["act_gate"][name]["allowed"] for name in order)
    await _trigger(hass, *order)
    assert not on and not off and not tracker.state["held"]
