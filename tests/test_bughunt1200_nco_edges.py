"""Regression cases for native approval and generation fences."""
from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml import native_profiles as profiles
from tests.test_1086_live_provider import call
from tests.test_1086_nc1_trim_shadow import blueprint, prepare, real_reload  # noqa: F401
from tests.test_1086_profiles import edit


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("stage", ["inventory", "configuration"])
async def test_profile_save_fenced_if_entry_unloads_before_commit(hass, tmp_path, monkeypatch, stage):
    entry, _, _ = await prepare(hass, tmp_path)
    try:
        runtime = entry.runtime_data.control.native
        view = await call(hass, entry, "read_profiles")
        msg = edit(view, profiles.ROOM, setpoint=22)
        with monkeypatch.context() as patch:
            if stage == "inventory":
                original = runtime.inventory

                async def inventory(cycle):
                    result = await original(cycle)
                    patch.setattr(runtime, "stopped", True)
                    return result

                patch.setattr(runtime, "inventory", inventory)
            else:
                original_yaml = profiles.async_hass_config_yaml

                async def config(hass):
                    result = await original_yaml(hass)
                    patch.setattr(runtime, "stopped", True)
                    return result

                patch.setattr(profiles, "async_hass_config_yaml", config)
            await call(hass, entry, "save_profile", error="no_verified_source", **msg)
        after = await call(hass, entry, "read_profiles")
        assert after["revision"] == view["revision"]
        assert after["profiles"][profiles.ROOM] == view["profiles"][profiles.ROOM]
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_profile_save_does_not_commit_obsolete_registry_snapshot(hass, tmp_path, monkeypatch):
    from tests.test_1086_nc1_trim_shadow import TARGET

    entry, _, _ = await prepare(hass, tmp_path)
    try:
        view = await call(hass, entry, "read_profiles")
        msg = edit(view, profiles.ROOM, setpoint=22)
        with monkeypatch.context() as patch:
            original_yaml = profiles.async_hass_config_yaml
            original_identity = profiles.identity

            async def config(hass):
                result = await original_yaml(hass)
                patch.setattr(profiles, "identity",
                              lambda h, e: None if e == TARGET else original_identity(h, e))
                return result

            patch.setattr(profiles, "async_hass_config_yaml", config)
            await call(hass, entry, "save_profile", error="binding_changed", **msg)
        after = await call(hass, entry, "read_profiles")
        assert after["revision"] == view["revision"]
        assert after["profiles"][profiles.ROOM] == view["profiles"][profiles.ROOM]
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


async def test_onecta_offset_review_ignores_a_bridge_owned_by_another_dcm(hass):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.daikin_cycle_ml import native_pairing as pairing
    from custom_components.daikin_cycle_ml.const import DOMAIN
    from tests.test_1334_adapter_isolation import _role
    from tests.test_1474_options import options
    from tests.test_1535_room_stop import home

    s = home(hass)
    offset = _role(hass, s.cloud, "number", "gw_offset", "leaving_water_offset", state="0", min=-10, max=10, step=1)
    _role(hass, s.cloud, "sensor", "gw_mode", "setpointmode", state="weather_dependent")
    foreign = s.role(s.device("second_LWT"), "sensor", "P1P2MQTT_second_S0_Deviation_Heating_0", "second", "0")
    # Two unclaimed bridges remain ambiguous. Only an independently known
    # foreign installation is excluded; never guess across physical pumps.
    row, = pairing.review_candidates(hass, s.entry, "onecta-heating_offset")
    assert not row["selectable"] and row["reason"] == "ambiguous"
    MockConfigEntry(domain=DOMAIN, data={"source_sensor": foreign}).add_to_hass(hass)
    row, = pairing.review_candidates(hass, s.entry, "onecta-heating_offset")
    assert row["feedback"] == s.readback and row["selectable"]
    flow = options(hass, s.entry)
    await flow.async_step_native_pairing({"route": "onecta-heating_offset"})
    result = await flow.async_step_native_pairing_target({"target": offset})
    assert result["step_id"] == "native_pairing_confirm"


@pytest.mark.parametrize("change", ["reserved", "generation"])
async def test_cannot_remove_review_if_native_owner_changes_during_journal_read(hass, change):
    from types import SimpleNamespace as NS

    from custom_components.daikin_cycle_ml.native_pairing import administer, reviewed_p1p2
    from custom_components.daikin_cycle_ml.native_provider import Blocked
    from tests.test_1461_p1p2_review import confirm, site

    s = site(hass)
    await confirm(hass, s)
    runtime = NS(provider=None, transfer=None, reserved=False, live=NS(field=NS(pins={})))

    async def read():
        if change == "reserved":
            runtime.reserved = True
        else:
            s.entry.runtime_data.control.native = NS(reserved=True)
        return

    runtime.journal = NS(read=read)
    s.entry.runtime_data = NS(control=NS(native=runtime))
    with pytest.raises(Blocked, match="route_in_use"):
        await administer(hass, s.entry, "admin",
                         {"action": "remove", "backend": "p1p2", "operation": "heating_offset"})
    assert reviewed_p1p2(hass, s.entry) is not None


async def test_pairing_write_holds_the_entry_lock_through_store_commit(hass, monkeypatch):
    import asyncio
    from types import SimpleNamespace as NS

    from custom_components.daikin_cycle_ml.native_pairing import _review, administer, reviewed_p1p2
    from tests.test_1461_p1p2_review import confirm, site

    s = site(hass)
    await confirm(hass, s)

    async def read():
        return None

    runtime = NS(provider=None, transfer=None, reserved=False, live=NS(field=NS(pins={})),
                 journal=NS(read=read), lock=asyncio.Lock())
    s.entry.runtime_data = NS(control=NS(native=runtime))
    store = _review(hass).store
    original = store.async_save
    checked = []

    async def save(data):
        checked.append(runtime.lock.locked())
        await original(data)

    monkeypatch.setattr(store, "async_save", save)
    await administer(hass, s.entry, "admin",
                     {"action": "remove", "backend": "p1p2", "operation": "heating_offset"})
    assert checked == [True]
    assert reviewed_p1p2(hass, s.entry) is None


async def test_review_waiting_for_entry_lock_cannot_cross_new_generation(hass):
    import asyncio
    from types import SimpleNamespace as NS

    from custom_components.daikin_cycle_ml.native_pairing import administer, reviewed_p1p2
    from custom_components.daikin_cycle_ml.native_provider import Blocked
    from tests.test_1461_p1p2_review import confirm, site

    s = site(hass)
    await confirm(hass, s)

    async def read():
        return None

    runtime = NS(provider=None, transfer=None, reserved=False, live=NS(field=NS(pins={})),
                 journal=NS(read=read), lock=asyncio.Lock())
    s.entry.runtime_data = NS(control=NS(native=runtime))
    async with runtime.lock:
        task = asyncio.create_task(administer(hass, s.entry, "admin",
                                   {"action": "remove", "backend": "p1p2", "operation": "heating_offset"}))
        await asyncio.sleep(0)
        s.entry.runtime_data.control.native = NS(reserved=True)
    with pytest.raises(Blocked, match="route_in_use"):
        await task
    assert reviewed_p1p2(hass, s.entry) is not None


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_trim_profile_save_fenced_after_original_journal_read(hass, tmp_path, monkeypatch):
    entry, _, _ = await prepare(hass, tmp_path)
    try:
        runtime = entry.runtime_data.control.native
        view = await call(hass, entry, "read_profiles")
        msg = edit(view, profiles.TRIM)
        with monkeypatch.context() as patch:
            journal_class = type(runtime.journal)
            original = journal_class.read

            async def read(journal):
                result = await original(journal)
                if journal is runtime.journal:
                    patch.setattr(runtime, "stopped", True)
                return result

            patch.setattr(journal_class, "read", read)
            await call(hass, entry, "save_profile", error="no_verified_source", **msg)
        after = await call(hass, entry, "read_profiles")
        assert after["revision"] == view["revision"]
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_profile_read_cannot_publish_obsolete_generation_after_transaction(hass, tmp_path, monkeypatch):
    entry, _, _ = await prepare(hass, tmp_path)
    try:
        runtime = entry.runtime_data.control.native
        await call(hass, entry, "read_profiles")
        with monkeypatch.context() as patch:
            original = hass.async_add_executor_job

            async def executor(fn, *args):
                result = await original(fn, *args)
                if fn is profiles.transact:
                    patch.setattr(runtime, "stopped", True)
                return result

            patch.setattr(hass, "async_add_executor_job", executor)
            await call(hass, entry, "read_profiles", error="no_verified_source")
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
