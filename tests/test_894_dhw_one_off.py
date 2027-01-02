"""One-off request tests use HA and the real Smart Hot Water YAML, never a bridge."""
from __future__ import annotations

import asyncio
import copy
import time
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.dhw_one_off import ACK_WAIT_S, STORE_KEY
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
from custom_components.daikin_cycle_ml.services import async_register_services
from homeassistant.core import Context, SupportsResponse
from homeassistant.exceptions import Unauthorized
from tests.test_574_blueprints import DCM, HASS, _run, _setup, _stop
from tests.test_642_smart_hot_water_bp import ME, _attrs, _ctrl

SWITCH = "switch.test_dhw"


class _DB:
    def __init__(self):
        self.rows = {}
        self.fail = False

    async def async_get_model_state(self, key):
        return copy.deepcopy(self.rows.get(key))

    async def async_set_model_state(self, key, value):
        if self.fail:
            raise OSError("test storage error")
        self.rows[key] = copy.deepcopy(value)


class _Rig:
    def __init__(self, hass, admin):
        self.hass = hass
        self.admin = admin
        self.now = time.time()
        self.goal = 53.0
        self.tank = 42.0
        self.start = self.now + 600
        self.due = self.now + 3*3600
        self.writes = []
        entry = MockConfigEntry(domain=DOMAIN, entry_id="E1")
        entry.add_to_hass(hass)
        self.coord = SimpleNamespace(
            entry=entry, db=_DB(), dhw_present=True, dhw_usage={},
            control=SimpleNamespace(state={"held": {}}),
            dhw_schedule={"legionella": {"status": "off", "scheduled": {"enabled": 0}}},
            data=SimpleNamespace(attrs={}, state="idle", mode="unknown", last_success_ts=self.now),
        )
        entry.runtime_data = self.coord
        self.usage = self._new_tracker()

    def _new_tracker(self):
        tracker = DhwUsage(self.hass, self.coord)
        tracker._tank_measurement = lambda: (self.tank, self.now)
        tracker.extra_boost_preview = self._preview
        self.coord.dhw_tank = tracker
        return tracker

    def _preview(self, now, *, deadline=None, look_ahead=False):
        return {"state": "preview", "start_ts": max(now, self.start), "ready_by_ts": deadline or self.due,
                "target_c": self.goal, "reason": "cop"}

    async def setup(self, tmp_path, *, ready=True, mode="act"):
        await async_register_services(self.hass)
        self.hass.states.async_set(SWITCH, "off")
        await _ctrl(self.hass, allowed=ready)
        self.calls = await _setup(
            self.hass, tmp_path, "smart_hot_water.yaml", {"strategy": "extra", "run_mode": mode},
            _attrs({"p1p2": {"dhw_boost": SWITCH}}, None))
        self.hass.services.async_register(DOMAIN, "write_dhw_control", self._dispatch, supports_response=SupportsResponse.ONLY)
        await self.usage.one_off.async_load()

    async def call(self, service="request_dhw_boost", *, context=None, **data):
        return await self.hass.services.async_call(DOMAIN, service, {"entry_id": "E1", **data},
                                                  blocking=True, return_response=True,
                                                  context=context or Context(user_id=self.admin.id))

    async def _dispatch(self, call):
        data = call.data
        if await self.usage.one_off.async_claim(data["request_id"], data["automation"], data["entity"], self.now):
            self.writes.append(data)
            return {"applied": True}
        return {"applied": False}

    def advance(self, now):
        self.now = now
        self.coord.data.last_success_ts = now

    def _cycle_sensor(self, signal):
        attrs = _attrs({"p1p2": {"dhw_boost": SWITCH}}, None)
        attrs["automation"]["dhw_one_off"] = signal
        self.hass.states.async_set(DCM, "running", attrs)


@HASS
async def test_user_queues_and_yaml_submits_only_once_even_after_restart(hass, tmp_path, hass_admin_user, freezer):
    r = _Rig(hass, hass_admin_user)
    await r.setup(tmp_path)
    assert (await r.call())["state"] == "preview"
    a, b = await asyncio.gather(r.call(mode="queue"), r.call(mode="queue"))
    req = a["request_id"]
    assert a["state"] == "scheduled" and a["ready_by_ts"] == r.due
    assert req == b["request_id"] and a["boost_mode"] == "switch" and "target_c" not in a
    assert r.writes == []
    r.advance(r.start)
    await r.usage.one_off.async_tick(r.now)
    signal = r.usage.one_off.signal(r.now)
    assert signal["want"] is True and signal["request_id"] == req
    r._cycle_sensor(signal)
    await _run(hass)
    assert len(r.writes) == 1 and not r.calls["switch.turn_on"]
    assert r.coord.db.rows[STORE_KEY]["state"] == "dispatched"
    # Restore a coordinator before any bridge readback. Even a stale HA
    # automation render cannot spend the same request ID again.
    r.usage = r._new_tracker()
    await r.usage.one_off.async_load()
    assert r.usage.one_off.public(r.now)["state"] == "scheduled"
    await _run(hass)
    assert len(r.writes) == 1
    r.advance(r.start + ACK_WAIT_S + 1)
    await r.usage.one_off.async_tick(r.now)
    assert r.usage.one_off.public(r.now)["reason"] == "start_unconfirmed"
    await _stop(hass)


@HASS
async def test_stale_tank_waits_and_native_run_can_satisfy_without_a_command(hass, tmp_path, hass_admin_user):
    r = _Rig(hass, hass_admin_user)
    await r.setup(tmp_path)
    queued = await r.call(mode="queue")
    r.advance(r.start)
    r.tank = None
    await r.usage.one_off.async_tick(r.now)
    assert r.usage.one_off.public(r.now)["state"] == "scheduled"
    assert not r.usage.one_off.signal(r.now)["want"]
    r.tank = r.goal + .5
    await r.usage.one_off.async_tick(r.now)
    assert r.usage.one_off.public(r.now)["state"] == "satisfied"
    assert r.usage.one_off.signal(r.now) is None and not r.writes
    assert not await r.usage.one_off.async_claim(queued["request_id"], ME, SWITCH, r.now)
    await _stop(hass)


@HASS
async def test_storage_failure_revokes_start_permission_but_still_expires(hass, tmp_path, hass_admin_user):
    r = _Rig(hass, hass_admin_user)
    await r.setup(tmp_path)
    assert (await r.call(mode="queue"))["state"] == "scheduled"
    r.advance(r.start)
    q = r.usage.one_off
    await q.async_tick(r.now)
    assert q.signal(r.now)["want"]
    await q.async_tick(r.now, allow_start=False)
    assert q.public(r.now)["state"] == "scheduled"
    assert not q.signal(r.now)["want"]
    r.advance(r.due)
    await q.async_tick(r.now, allow_start=False)
    assert q.public(r.now)["state"] == "expired"
    assert not r.writes
    await _stop(hass)


@HASS
async def test_cancel_stale_identity_permissions_and_expiry(hass, tmp_path, hass_admin_user, hass_read_only_user):
    r = _Rig(hass, hass_admin_user)
    await r.setup(tmp_path)
    first = await r.call(mode="queue")
    with pytest.raises(Unauthorized):
        await r.call("cancel_dhw_boost", request_id=first["request_id"], context=Context(user_id=hass_read_only_user.id))
    assert (await r.call("cancel_dhw_boost", request_id="other"))["state"] == "scheduled"
    assert (await r.call("cancel_dhw_boost", request_id=first["request_id"]))["state"] == "cancelled"
    second = await r.call(mode="queue")
    assert second["request_id"] != first["request_id"]
    assert (await r.call("cancel_dhw_boost", request_id=first["request_id"]))["state"] == "scheduled"
    r.advance(r.due)
    await r.usage.one_off.async_tick(r.now)
    assert r.usage.one_off.public(r.now)["state"] == "expired"
    assert r.usage.one_off.signal(r.now) is None and not r.writes
    await _stop(hass)


@HASS
@pytest.mark.parametrize("old,ready,mode,reason", [
    (True, True, "act", "blueprint_update"),
    (False, False, "act", "not_ready"),
    (False, True, "advise", "not_ready"),
])
async def test_old_import_or_missing_separate_act_approval_is_ineligible(
    hass, tmp_path, hass_admin_user, old, ready, mode, reason,
):
    r = _Rig(hass, hass_admin_user)
    await r.setup(tmp_path, ready=ready, mode=mode)
    entity = next(e for e in hass.data["automation"].entities if e.entity_id == ME)
    if old:
        # Past imported YAML has no protocol marker in the compiled variables.
        entity._variables.variables.pop("one_off_protocol")
    refused = await r.call(mode="queue")
    assert refused["state"] == "unavailable" and refused["reason"] == reason
    assert not refused["can_request"] and not r.writes
    await _stop(hass)


@HASS
async def test_active_needs_readback_and_actual_heating_and_cancel_stops_want(hass, tmp_path, hass_admin_user):
    r = _Rig(hass, hass_admin_user)
    await r.setup(tmp_path)
    queued = await r.call(mode="queue")
    req = queued["request_id"]
    r.advance(r.start)
    await r.usage.one_off.async_tick(r.now)
    assert await r.usage.one_off.async_claim(req, ME, SWITCH, r.now)
    r.coord.control.state["held"] = {SWITCH: {"dhw_request_id": req, "dhw_dispatched": True, "value": "on"}}
    r.hass.states.async_set(SWITCH, "on")
    await r.usage.one_off.async_tick(r.now)
    assert r.usage.one_off.public(r.now)["state"] == "scheduled"
    r.coord.data.state, r.coord.data.mode = "running", "dhw"
    r.advance(r.start + 60)
    await r.usage.one_off.async_tick(r.now)
    assert r.usage.one_off.public(r.now)["state"] == "active"
    assert r.usage.one_off.signal(r.now)["want"] is True
    assert (await r.call("cancel_dhw_boost", request_id=req))["state"] == "cancelled"
    assert r.usage.one_off.signal(r.now)["want"] is False
    await _stop(hass)


@HASS
async def test_storage_error_never_exposes_executable_request(hass, tmp_path, hass_admin_user):
    r = _Rig(hass, hass_admin_user)
    await r.setup(tmp_path)
    r.coord.db.fail = True
    blocked = await r.call(mode="queue")
    assert blocked["state"] == "unavailable" and blocked["reason"] == "storage_unavailable"
    assert not blocked["can_request"] and r.usage.one_off.signal(r.now) is None
    await _stop(hass)


@HASS
@pytest.mark.parametrize("pre_upgrade", [False, True])
async def test_one_off_uses_real_shared_dispatch(hass, tmp_path, monkeypatch, pre_upgrade):
    from unittest.mock import AsyncMock

    from tests.test_893_shared_dhw import SMART, SOLAR, SWITCH, _fixture, _trigger

    tracker, on, _off, attrs = await _fixture(hass, tmp_path, monkeypatch, mode="advise", pre_upgrade=pre_upgrade)
    claim = AsyncMock(side_effect=[True, False])
    tracker.coordinator.dhw_tank = SimpleNamespace(water_off=lambda now: None, one_off=SimpleNamespace(async_claim=claim, permits_dispatch=lambda *_: True))
    attrs["automation"]["dhw_one_off"] = {
        "want": True, "automation": SMART, "entity": SWITCH, "request_id": "request-once",
        "reason": "cop", "target_c": 53,
        "boost": {"start_ts": time.time(), "reheat_ts": time.time() + 3600, "minutes": 60},
    }
    hass.states.async_set(DCM, "running", attrs)

    await _trigger(hass, SOLAR, SMART)
    if not pre_upgrade:
        assert not on and not tracker.state["held"] and not claim.await_count
        return
    assert len(on) == 1
    assert tracker.state["held"][SWITCH]["dhw_request_id"] == "request-once"
    assert claim.await_count == 1 and claim.await_args.args[:3] == ("request-once", SMART, SWITCH)
    await _trigger(hass, SMART)
    assert len(on) == 1 and claim.await_count == 1


def test_corrupt_queue_rows_and_unsupported_automation_are_ignored():
    from custom_components.daikin_cycle_ml.dhw_one_off import (
        _compiled_inputs,
        _safe_record,
        _same_number,
    )

    row = dict(state="scheduled", request_id="r", automation="a", entity="e",
               created_ts=100, start_ts=200, ready_by_ts=300, target_c=45)
    assert _safe_record(row)["target_c"] == 45
    for corruption in ({"state": "bogus"}, {"request_id": ""}, {"start_ts": None},
                       {"ready_by_ts": 50}, {"target_c": 200}, {"state": "active"}):
        assert _safe_record({**row, **corruption}) == {}
    assert _compiled_inputs(SimpleNamespace(data={
        "automation": SimpleNamespace(entities=[SimpleNamespace()],)})) == {}
    assert _same_number(52, "52.0") and not _same_number(52, "unavailable")


@HASS
async def test_queue_hold_checks_keep_native_heating_and_temperature_limits(hass, tmp_path, hass_admin_user, monkeypatch):
    from custom_components.daikin_cycle_ml import dhw_one_off as mod
    from homeassistant.util import dt as dt_util

    r = _Rig(hass, hass_admin_user)
    await r.setup(tmp_path)
    q = r.usage.one_off
    row = dict(entity=SWITCH, method="switch", target_c=53)
    for patch, expected in [
        ({"last_success_ts": None}, "tank_stale"),
        ({"attrs": {mod.ATTR_DEFROST_OPERATION: True}}, "defrost"),
        ({"attrs": {mod.ATTR_BUH_STEP2: True}}, "backup_heat"),
        ({"state": "running"}, "equipment_busy"),
    ]:
        with monkeypatch.context() as m:
            for key, value in patch.items():
                m.setattr(r.coord.data, key, value)
            assert q._may_start(r.now, row) == expected
    with monkeypatch.context() as m:
        m.setattr(r.usage, "water_off", lambda now: True)       # #2030: read now, whatever the last refresh said
        assert q._may_start(r.now, row) == "dhw_off"
    r.coord.dhw_schedule = {"source": "schedule", "legionella": {"status": "off", "scheduled": {"enabled": 0}}}
    with monkeypatch.context() as m:
        m.setattr(mod.comfort, "_schedule", lambda *_: r.now + 5)
        assert q._may_start(r.now, row) == "native_reheat"
    wall = dt_util.as_local(dt_util.utc_from_timestamp(r.now))
    hour = wall.hour + wall.minute / 60 + wall.second / 3600
    for guard, expected in [
        ({}, "disinfection_guard"),
        ({"start_hour": (hour + .1) % 24, "duration_min": 30}, "disinfection_guard"),
        ({"start_hour": (hour - .1) % 24, "duration_min": 30}, "disinfection_guard"),
        ({"start_hour": (hour + 12) % 24, "duration_min": 30}, None),
    ]:
        r.coord.dhw_schedule = {"legionella": {"status": "scheduled", "scheduled": {"enabled": 1, **guard}}}
        assert q._may_start(r.now, row) == expected
    with monkeypatch.context() as m:
        # Defensive check: an inconsistent normalized schedule cannot admit a boost.
        m.setattr(mod, "hygiene_schedule", lambda *_: {"legionella": {
            "status": "ok", "scheduled": {"enabled": 1, "start_hour": None, "duration_min": 30}}})
        assert q._may_start(r.now, row) == "disinfection_guard"
    r.coord.dhw_schedule = {"legionella": {"status": "off", "scheduled": {"enabled": 0}}}
    hass.states.async_set(SWITCH, "on")
    assert q._may_start(r.now, row) == "equipment_busy"
    row.update(entity="number.dhw", method="target")
    assert q._may_start(r.now, row) == "unsupported_actuator"
    for live, attrs, provenance, expected in [
        ("bogus", {}, "configured", "unsupported_actuator"),
        ("48", {}, "configured", "unsupported_actuator"),
        ("48", {"max": 55}, "observed", "unsupported_actuator"),
        ("53", {"max": 55}, "configured", "unsupported_actuator"),
        ("48", {"max": 55}, "configured", None),
    ]:
        hass.states.async_set(row["entity"], live, attrs)
        monkeypatch.setattr(r.usage, "setpoint", lambda source=provenance: (54, source))
        assert q._may_start(r.now, row) == expected
    q.row = {**row, "request_id": "r"}
    r.coord.control.state["held"][row["entity"]] = {
        "dhw_request_id": "r", "dhw_dispatched": True, "value": "48.0",
    }
    assert q._readback()
    hass.states.async_remove(row["entity"])
    assert not q._readback()
    await _stop(hass)


@HASS
async def test_candidate_fails_closed_for_changed_sensor_or_actuator(hass, tmp_path, hass_admin_user, monkeypatch):
    from custom_components.daikin_cycle_ml import dhw_one_off as mod

    r = _Rig(hass, hass_admin_user)
    await r.setup(tmp_path)
    q = r.usage.one_off
    good = {"dcm_in": "", "one_off_protocol": mod.PROTOCOL, "strategy": "extra",
            "run_mode_in": "act", "method_in": "auto"}
    instance = {"blueprint": "smart_hot_water", "enabled": True, "target": SWITCH, "target_unique_entry": "E1"}
    number = "number.test_dhw"
    attrs = _attrs({"espaltherma_v2": {"dhw_target": number}}, None)
    hass.states.async_set(DCM, "running", attrs)
    hass.states.async_set(number, "46", {"max": 60})

    for input_changes, instance_changes, expected in [
        ({"dcm_in": None}, {}, "not_ready"),
        ({"dcm_in": "sensor.invalid"}, {}, "not_ready"),
        ({}, {"target_unique_entry": "other"}, "unsupported_actuator"),
        ({"entity_in": "switch.other"}, {}, "unsupported_actuator"),
        ({}, {}, "unsupported_actuator"),
    ]:
        monkeypatch.setattr(mod, "_compiled_inputs", lambda *_, changes=input_changes: {ME: {**good, **changes}})
        monkeypatch.setattr(mod, "discover_instances", lambda *_, changes=instance_changes: {ME: {**instance, **changes}})
        assert q._candidate() == (None, expected)

    instance["target"] = number
    monkeypatch.setattr(mod, "_compiled_inputs", lambda *_: {ME: good, "automation.clone": good})
    monkeypatch.setattr(mod, "discover_instances", lambda *_: {ME: instance})
    assert q._candidate()[0]["method"] == "target"
    hass.states.async_set(number, "unknown")
    assert q._candidate() == (None, "unsupported_actuator")
    hass.states.async_set(number, "46")
    control_id = attrs["entity_map"]["sensor"]["control"]
    gate = hass.states.get(control_id)
    hass.states.async_set(control_id, gate.state, {"act_gate": {ME: {"allowed": True},
                                                                "automation.clone": {"allowed": True}}})
    monkeypatch.setattr(mod, "discover_instances", lambda *_: {ME: instance, "automation.clone": instance})
    assert q._candidate() == (None, "ambiguous_actuator")
    hass.services.async_remove(DOMAIN, mod.CONTROL_SERVICE)
    assert q._candidate() == (None, "ownership_unavailable")
    await _stop(hass)


@HASS
async def test_one_off_contingencies_do_not_extend_deadline_or_double_spend(hass, tmp_path, hass_admin_user, monkeypatch):
    from custom_components.daikin_cycle_ml import dhw_one_off as mod

    r = _Rig(hass, hass_admin_user)
    await r.setup(tmp_path)
    q = r.usage.one_off
    current = []
    r.coord.async_update_listeners = lambda: current.append(q.row["state"])
    propose = {"state": "satisfied"}
    monkeypatch.setattr(r.usage, "extra_boost_preview", lambda *_a, **_kw: propose)
    assert (await q.async_request(r.now))["state"] == "satisfied"
    propose.update(state="preview", start_ts=None)
    assert (await q.async_request(r.now))["reason"] == "plan_unavailable"
    propose.update(start_ts=r.start, ready_by_ts=r.due, target_c=53)
    queued = await q.async_request(r.now)
    assert queued["state"] == "scheduled" and current
    assert q.public(r.due)["reason"] == "deadline_passed"
    r.advance(r.start)
    propose["start_ts"] = r.start + mod.SLOT_TOLERANCE_S + 5
    await q.async_tick(r.now)
    assert q.row["replanned"] and q.row["start_ts"] == propose["start_ts"]
    assert q.row["ready_by_ts"] == r.due
    r.advance(propose["start_ts"])
    propose["start_ts"] += mod.SLOT_TOLERANCE_S + 5
    await q.async_tick(r.now)
    assert q.row["start_ts"] == r.now
    propose["start_ts"] = r.now
    await q.async_tick(r.now)
    assert await q.async_claim(queued["request_id"], ME, SWITCH, r.now)
    assert not await q.async_claim(queued["request_id"], ME, SWITCH, r.now)
    q.row["state"] = "active"
    await q.async_tick(r.now)
    assert q.row["reason"] == "manual_override"

    propose.update(start_ts=r.now, ready_by_ts=r.due)
    queued = await q.async_request(r.now)
    r.coord.db.fail = True
    assert (await q.async_cancel(queued["request_id"], r.now))["reason"] == "storage_unavailable"
    await q.async_tick(r.now)

    async def bad_load(_key):
        raise OSError("temporary read failure")

    monkeypatch.setattr(r.coord.db, "async_get_model_state", bad_load)
    fresh = r._new_tracker().one_off
    await fresh.async_load()
    assert fresh.public(r.now)["act_blocked"] == "storage_unavailable"
    await _stop(hass)


@HASS
async def test_one_off_rechecks_slot_and_preserves_confirmed_hold(hass, tmp_path, hass_admin_user, monkeypatch):
    r = _Rig(hass, hass_admin_user)
    await r.setup(tmp_path)
    q = r.usage.one_off
    await q.async_request(r.now)
    row = q.row.copy()
    await q.async_tick(r.now)
    assert q.signal(r.now)["want"] is False
    r.advance(r.start)
    for plan in (
        {"state": "unavailable"},
        {"state": "preview", "start_ts": r.now - 1, "target_c": 53},
        {"state": "preview", "start_ts": r.now, "target_c": 54},
        {"state": "satisfied"},
    ):
        q.row = row.copy()
        monkeypatch.setattr(r.usage, "extra_boost_preview", lambda *_a, value=plan, **_kw: value)
        guard = q._may_start
        with monkeypatch.context() as m:
            if plan.get("target_c") == 54:
                m.setattr(q, "_may_start", lambda now, candidate, original=guard: (
                    "unsupported_actuator" if candidate["target_c"] == 54 else original(now, candidate)))
            await q.async_tick(r.now)
        assert q.signal(r.now) is None if plan["state"] == "satisfied" else not q.signal(r.now)["want"]
    q.row = {**row, "state": "active", "claimed_ts": r.now}
    r.coord.control.state["held"][SWITCH] = {"dhw_request_id": row["request_id"], "dhw_dispatched": True}
    await q.async_tick(r.now)
    assert q.row["state"] == "active"
    await _stop(hass)


@HASS
@pytest.mark.parametrize("scenario", ["missing_queue", "cancelled", "manual_takeover", "cancelled_after_takeover", "gate_revoked", "cancelled_after_claim"])
async def test_dispatch_refuses_unowned_request_after_persisting_hold(hass, tmp_path, monkeypatch, scenario):
    from tests.test_893_shared_dhw import SMART, SWITCH, _fixture

    tracker, on, _off, _attrs = await _fixture(hass, tmp_path, monkeypatch, mode="advise")

    async def claim(request_id, automation, entity, now):
        assert (request_id, automation, entity) == ("reheat-only-once", SMART, SWITCH)
        if scenario in {"manual_takeover", "cancelled_after_takeover"}:
            tracker.state["held"].pop(SWITCH)
        return scenario not in {"cancelled", "cancelled_after_takeover"}

    if scenario != "missing_queue":
        tracker.coordinator.dhw_tank = SimpleNamespace(water_off=lambda now: None, one_off=SimpleNamespace(
            async_claim=claim, permits_dispatch=lambda *_: scenario != "cancelled_after_claim"))
    checks = iter([True, True, scenario != "gate_revoked"])
    request = {"entity": SWITCH, "method": "switch", "operation": "start", "automation": SMART,
               "blueprint": "smart_hot_water", "kind": "start", "old": "off", "new": "on",
               "request_id": "reheat-only-once", "max_hold_h": 1}
    assert not (await tracker.async_dhw_write(request, Context(), [], lambda: next(checks)))["applied"]
    assert not on and not tracker.state["held"]


@HASS
async def test_dispatched_claim_rechecks_deadline_method_target_and_cancellation(hass, tmp_path, hass_admin_user, monkeypatch):
    r = _Rig(hass, hass_admin_user)
    await r.setup(tmp_path)
    q = r.usage.one_off
    q.row = {"state": "dispatched", "request_id": "test-reheat", "ready_by_ts": r.now + 300,
             "method": "switch", "target_c": 53}
    may_start = SimpleNamespace(reason=None)
    monkeypatch.setattr(q, "_may_start", lambda *_: may_start.reason)
    assert not q.permits_dispatch("another-reheat", "switch", "on", r.now)
    assert not q.permits_dispatch("test-reheat", "target", 53, r.now)
    assert not q.permits_dispatch("test-reheat", "switch", "on", r.now + 300)
    assert q.permits_dispatch("test-reheat", "switch", "on", r.now)
    may_start.reason = "tank_stale"
    assert not q.permits_dispatch("test-reheat", "switch", "on", r.now)
    may_start.reason = None
    q.row.update(method="target")
    assert not q.permits_dispatch("test-reheat", "target", 57, r.now)
    assert q.permits_dispatch("test-reheat", "target", 53, r.now)
    q.row.update(state="cancelled")
    assert not q.permits_dispatch("test-reheat", "target", 53, r.now)


@HASS
async def test_cancel_without_a_tank_never_guesses_a_request(hass, tmp_path, hass_admin_user):
    r = _Rig(hass, hass_admin_user)
    await r.setup(tmp_path)
    r.coord.dhw_tank = None
    result = await r.call("cancel_dhw_boost", request_id="unknown")
    assert result == {"state": "unavailable", "reason": "no_tank", "can_preview": False,
                      "can_request": False, "can_cancel": False}
    assert not r.writes
    await _stop(hass)

@pytest.fixture(autouse=True)
def current_installer_fields(monkeypatch):
    from tests.test_1614_tank_target import simulated_installer_fields
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_target.hygiene_fields", simulated_installer_fields)
