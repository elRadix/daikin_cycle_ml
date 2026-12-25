"""Explicit opt-in HA matrix. Requires pinned upstream sources and an isolated HA test instance."""

import os
import time
from contextlib import contextmanager
from dataclasses import replace
from itertools import count
from types import SimpleNamespace as NS

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import native_fleet
from custom_components.daikin_cycle_ml.native_execution import FEATURE
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from tests.ha_upstream_devices import Bus, Cloud, Ram
from tests.test_1086_device_reports import gateway, reporter, wire
from tests.test_1086_field_recovery import Owner, disable, tick
from tests.test_1086_live_provider import BUDGET, P12, V2, blueprint, call, pilot, real_reload  # noqa: F401
from tests.test_1086_live_routes import HOT, MILD, SUN

DEVICES = {P12: Bus, V2: Ram, "onecta": Cloud}


class Monitor:
    """Sign simulator observations only after the assertions inside each incident succeed."""

    def __init__(self, hass, site, freezer, model=None):
        self.site = site
        self.client = gateway(hass, site)
        self.freezer = freezer
        self.sequence = count(1)
        self.equipment = dict(model=model or "simulated-" + site.scope["backend"], firmware="fixture-1", zone="main")
        site.pin["equipment"] = self.equipment.copy()

    @contextmanager
    def incident(self, kind):
        binding = self.site.scope["binding"]
        self.client.observe_incident(binding, kind, time.time())
        yield
        self.freezer.tick(1)
        self.client.observe_incident(binding, kind, time.time(), resolved=True, safe=True)

    async def send(self, value, **flags):
        event = await self.site.packet(next(self.sequence), value, **flags)
        del event["channel"]
        event["equipment"] = self.equipment
        event.update(binding=self.site.scope["binding"], source=self.site.scope["source"])
        await self.client.publish(event)


@pytest.fixture
def evidence(matrix_results):
    def collect(backend, **results):
        assert all(v["status"] == "GO" and not v["missing"] for v in results.values())
        group = matrix_results.setdefault(backend, {})
        assert not group.keys() & results.keys()
        group.update(results)

    return collect


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("backend", DEVICES)
@pytest.mark.parametrize("mode", ["ask", "act"] if os.getenv("DCM_EPRA_ACCEPTANCE") == "1" else ["act"])
async def test_control(
    hass, tmp_path, monkeypatch, freezer, hass_admin_user, backend, evidence, caplog, mode
):
    # Isolate native writes from the legacy ten-minute timer during simulated clock jumps.
    from tests import loop_clock

    from homeassistant.components.homeassistant.triggers import time_pattern

    async def inert_timer(*args, **kw):
        return lambda: None

    # Keep asyncio timers (including a busy SQLite retry) independent of device time.
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())
    monkeypatch.setattr(time_pattern, "async_attach_trigger", inert_timer)
    (tmp_path / ".storage").mkdir(exist_ok=True)
    # This targeted HA fixture does not load default_config. Real coordinator
    # alerts during restart must still go to the real notification service.
    assert await async_setup_component(hass, "persistent_notification", {})
    assert hass.services.has_service("persistent_notification", "create")
    device = await hass.async_add_executor_job(DEVICES[backend], tmp_path)
    entry, runtime, sensor, publish, writes, gate = await pilot(
        hass, tmp_path, monkeypatch, freezer, backend, mode, device=device
    )
    user = hass_admin_user.id

    async def flush():
        await hass.async_block_till_done(wait_background_tasks=True)

    async def panel():
        return (await call(hass, entry, "field_status", user=user))["backends"][backend]

    async def pair(**flags):
        for _ in range(2):
            freezer.tick(2)
            observed = await device.read()
            publish(observed)
            await flush()
            await monitor.send(observed, **flags)

    async def reload_entry(expected_writes):
        nonlocal runtime
        row = await runtime.journal.read()
        old = runtime
        assert await hass.config_entries.async_reload(entry.entry_id)
        await flush()
        runtime = entry.runtime_data.control.native
        assert runtime is not old and not old.current()
        saved = await runtime.journal.read()
        assert (
            saved.autonomy == row.autonomy and not saved.command and len(writes) == expected_writes
        )
        monkeypatch.setattr(
            runtime.tracker, "summary", lambda: {"act_gate": {"automation.nc1": gate}}
        )

    async def refresh(room):
        freezer.tick(1905)
        await flush()
        publish(await device.read())
        await flush()
        attrs = dict(cycle.attributes)
        attrs["automation"] = dict(attrs["automation"], room_c=room)
        hass.states.async_set(cycle.entity_id, cycle.state, attrs)
        entry.runtime_data.data.last_sample_ts = entry.runtime_data.data.last_success_ts = (
            time.time()
        )
        hass.states.async_set(BUDGET, str(100 - len(writes)))
        await runtime.tracker._on_hold_check()
        runtime.schedule()
        await flush()

    try:
        if backend != P12:
            er.async_get(hass).async_update_entity(
                sensor,
                translation_key=(
                    "lwt_target_feedback" if backend == V2 else "leaving_water_offset"
                ),
            )
        runtime.schedule()
        await flush()
        site = await wire(hass, tmp_path, NS(), FEATURE, entry.entry_id)
        model = entry.data["model"].upper()
        assert model == "EPRA12EAV3" and site.scope["backend"] == backend
        monitor = Monitor(hass, site, freezer, model)
        site.pin.update(
            ram_only=backend == V2, field_since=time.time(), expires=time.time() + 18000
        )
        assert (await panel())["supervised"]["status"] == "NO-GO"
        site.save()
        await pair()
        first = await panel()
        assert first["supervised"]["equipment"] is True
        assert first["supervised"]["reading"] == device.baseline and not writes
        assert first["autonomous"]["status"] == "NO-GO"
        view = runtime.status["commissioning"]
        await call(hass, entry, "select_" + mode, user=user, ticket=view["ticket"])
        assert len(writes) == 1, runtime.status
        if mode == "ask":
            wanted = runtime.provider.wanted.magnitude
            assert await device.read() == wanted != device.baseline
            assert (await panel())["supervised"]["missing"] == ["pending"]
            await pair()
            assert runtime.status["commissioning"]["state"] == "verified", runtime.status
            freezer.tick(2)
            publish(await device.read())
            await flush()
            await monitor.send(await device.read(), release=True)
            assert len(writes) == 1 and await device.read() == wanted
            await call(hass, entry, "ask_return", user=user, ticket=runtime.status["commissioning"]["ticket"])
            await pair(reserve=0)
            row = await runtime.journal.read()
            assert not row.command and not row.autonomy and len(writes) == 2
            assert await device.read() == device.baseline
            assert hass.states.is_state("automation.nc1", "on")
            evidence(backend, ask=dict(first["supervised"], model=model, requested=wanted,
                                        restored=await device.read(), writes=len(writes)))
            return
        cycle = runtime.provider.cycle()
        for index in (1, 2, 3):
            if index == 2:
                with monitor.incident("restart"):
                    await reload_entry(2)
                await refresh(21)
                await pair()
                # Keep the last reading available while the signed observation
                # expires. A disconnected sensor is a separate failure below.
                with monitor.incident("stale"):
                    freezer.tick(121)
                    assert hass.states.get(sensor).state not in ("unknown", "unavailable")
                    assert (await panel())["supervised"]["status"] == "NO-GO"
                    assert len(writes) == 2 and await device.read() == device.baseline
                    await refresh(21)
                    await pair()
                    assert (await panel())["supervised"]["reading"] == device.baseline
                with monitor.incident("outage"):
                    hass.states.async_set(sensor, "unavailable")
                    freezer.tick(121)
                    await flush()
                    assert (await panel())["supervised"]["status"] == "NO-GO"
                    await refresh(21)
                    await pair()
                    assert (await panel())["supervised"]["reading"] == device.baseline and len(
                        writes
                    ) == 2
                with monitor.incident("override"):
                    device.manual(device.baseline + 2)
                    runtime.tracker.state["changes"].append(
                        dict(
                            ts=time.time(),
                            by="user",
                            entity=site.scope["targets"][0],
                            new=await device.read(),
                        )
                    )
                    await pair()
                    assert (await panel())["supervised"]["status"] == "NO-GO"
                    assert len(writes) == 2 and await device.read() == device.baseline + 2
                    device.manual(device.baseline)
                    await pair()
                    assert (await panel())["supervised"]["status"] == "NO-GO"
                await refresh(20)
                await pair()
            elif index == 3:
                await refresh(20)
                await pair()
            assert len(writes) == 2 * index - 1, runtime.status
            assert await device.read() == runtime.provider.wanted.magnitude != device.baseline
            await pair()
            assert runtime.status["phase"] == "held", runtime.status
            if index < 3:
                freezer.tick(2)
                publish(await device.read())
                await flush()
                await monitor.send(await device.read(), release=True)
                await pair(reserve=0)
            else:
                with monitor.incident("stop"):
                    await call(hass, entry, "stop_unattended", user=user)
                    await pair(reserve=0)
                    assert not (await runtime.journal.read()).autonomy
                    assert hass.states.is_state("automation.nc1", "on")
                    assert await device.read() == device.baseline and len(writes) == 6
            assert len(writes) == 2 * index and await device.read() == device.baseline

        # Stop remains a veto. Reopen for a read-only evaluation without any grant.
        assert (await panel())["autonomous"]["status"] == "NO-GO"
        await reload_entry(6)
        await refresh(21)
        await pair()
        result = await panel()
        assert result["autonomous"].get("cycles") == 3, result
        assert len(writes) == 6
        automatic = result["autonomous"]
        assert set(automatic["drills"]) == {"restart", "override", "outage", "stop", "stale"}
        assert len(automatic["events"]) == 3
        for event in automatic["events"]:
            assert event["unattended"] and event["applied_at"] < event["measured"]
            assert event["before"] == event["restored"] == device.baseline != event["requested"]
        assert not (await runtime.journal.read()).command and entry.data["model"].upper() == model
        evidence(backend, supervised=first["supervised"], autonomous=automatic)
        freezer.tick(121)
        assert (await panel())["autonomous"]["status"] == "NO-GO"
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
    assert not [
        r
        for r in caplog.records
        if r.levelno >= 40 and r.name.startswith("custom_components.daikin_cycle_ml")
    ]


class RevisionOwner(Owner):
    async def compare_and_apply(self, expected, operation, original, transaction):
        if self.doc != expected:
            raise ValueError("revision changed")
        await super().compare_and_apply(expected, operation, original, transaction)


@pytest.mark.parametrize("name", [MILD, HOT, SUN])
async def test_removal(hass, tmp_path, freezer, name, monkeypatch, evidence):
    from custom_components.daikin_cycle_ml.native_commission import administer

    site = await reporter(hass, tmp_path, freezer, name)
    # The journal executor must share the same simulated clock as the HA event loop.
    monkeypatch.setattr(native_fleet, "time", NS(time=lambda: site.coordinator.data.last_sample_ts))
    owner = RevisionOwner(site)
    binding = site.scope["binding"]
    backend = site.scope["backend"]
    site.owner.field.owners[binding] = owner
    site.pin.update(retirement=True, field_since=time.time() - 1)
    monitor = Monitor(hass, site, freezer)
    site.save()

    async def sample(**flags):
        tick(site, freezer)
        value = site.hass.states.get(site.sensors[0]).state
        await monitor.send(value if name == MILD else float(value), **flags)

    async def status():
        data = await administer(site.runtime, "admin", {"action": "field_status"})
        return data["backends"][backend]["removal"]

    await sample()
    await sample()
    assert (await status())["status"] == "NO-GO"
    await disable(site, owner)
    assert await site.scan() == "deleting"
    assert await site.scan() == "removed"
    assert owner.doc.state == "absent"
    await sample(rollback=True, permitted=False)
    assert await site.scan() == "recreating"
    assert await site.scan() == "handback_pending"
    assert owner.doc.state == "disabled"
    calls = async_mock_service(hass, "automation", "turn_on")
    assert await site.scan() == "enabling"
    site.legacy("on")
    owner.doc = replace(owner.doc, state="enabled")
    assert await site.scan() == "restored"
    assert len(calls) == 1 and len(owner.operations) == 2
    await sample()
    assert (await status())["missing"] == ["edit_refused"]
    with monitor.incident("edit_refused"):
        stale = owner.doc
        owner.doc = changed = replace(stale, revision="4")
        with pytest.raises(ValueError, match="revision changed"):
            await owner.compare_and_apply(stale, "disable", stale.config, "stale")
        assert owner.doc == changed and len(owner.operations) == 2
    await sample()
    removal = await status()
    removal.update(
        feature=name,
        operations=len(owner.operations),
        handback_calls=len(calls),
        edit_refused=monitor.client.drills["edit_refused"],
    )
    evidence(backend, removal=removal)
    del site.owner.field.owners[binding]
    assert (await status())["status"] == "NO-GO"


@pytest.mark.parametrize("backend", ["p1p2", "onecta"])
async def test_emhass_tank_backend(hass, tmp_path, freezer, monkeypatch, backend):
    from tests.ha_upstream_devices import BusTank, CloudTank
    from tests.test_emhass_loop import exercise_tank_mode

    device = await hass.async_add_executor_job(BusTank if backend == "p1p2" else CloudTank, tmp_path)
    await exercise_tank_mode(hass, tmp_path, freezer, monkeypatch, backend, "act", device)


async def test_onecta_discovery_without_synthetic_feedback(hass, tmp_path):
    """Replay #1439 through upstream 6.2.4 discovery without editing any registry keys."""
    from tests.test_1338_native_pairing import _setup
    from tests.test_1474_options import options
    from tests.test_1334_adapter_isolation import _device

    cloud = await hass.async_add_executor_job(Cloud, tmp_path)
    from custom_components.daikin_onecta import number, sensor
    from custom_components.daikin_onecta.device import DaikinOnectaDevice

    device = DaikinOnectaDevice((await cloud.client.get_gateway_devices())[0])
    coordinator = NS(data={device.id: device}, async_update_listeners=lambda: None)

    def known(platform, uid):
        return False

    numbers = number._create_numbers(coordinator, known)
    sensors = sensor._create_device_sensors(coordinator, known)
    offset = next(n for n in numbers if n.translation_key == "leaving_water_offset")
    assert offset.native_unit_of_measurement == "°C"
    assert sensor.SENSOR_DESCRIPTIONS["leavingWaterOffset"].translation_key == "leavingwateroffset"
    assert all(s.translation_key not in ("leavingwateroffset", "leaving_water_offset", "leaving_water_offset_feedback")
               and s.unique_id != offset.unique_id + "_feedback" for s in sensors)

    # Keep upstream identities and group only siblings belonging to the same HA device.
    entry, _, _ = _setup(hass)
    owner, zone = _device(hass, "daikin_onecta", device.id)
    device.ha_device_id = zone.id
    for entity in [offset, *sensors]:
        if entity.device_info.identifiers == offset.device_info.identifiers:
            er.async_get(hass).async_get_or_create(
                "number" if entity is offset else "sensor", owner.domain, entity.unique_id,
                translation_key=entity.translation_key, config_entry=owner, device_id=zone.id)
    flow = options(hass, entry)
    result = await flow.async_step_native_pairing({"route": "onecta-heating_offset"})
    assert "no sensor confirms a change yet" in result["description_placeholders"]["preview"]
    assert not result["data_schema"].schema and flow._pairing_request is None
